"""Fine-tune image backbones as real/AI classifiers on Kaggle, calibrate them and score the benchmark.

Settings are CFX_* environment variables. A session has two GPUs, so CFX_RUNS trains one model on each:
"NAME=a,ARCH=...;NAME=b,ARCH=...". Outputs per run, in its own folder: model.safetensors + config.json,
val_scores.parquet, bench_scores.parquet and metrics.json.
"""

import io
import json
import math
import os
import random
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RUNS = os.environ.get("CFX_RUNS", "")

if RUNS:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "timm"], check=True)

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import timm
import torch
import torch.nn.functional as F
from PIL import Image, ImageEnhance
from safetensors.torch import save_file
from sklearn.metrics import roc_auc_score
from timm.optim import param_groups_layer_decay
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler

from views import _crop


def setting(name: str, default: str) -> str:
    return os.environ.get(f"CFX_{name}", default)


ARCH = setting("ARCH", "vit_pe_core_small_patch16_384.fb")
SIZE = int(setting("SIZE", "384"))
GEOMETRY = setting("GEOMETRY", "squash")  # squash: whole image to a square; crop: native-resolution crops
CROPS = int(setting("CROPS", "3"))
EPOCH_IMAGES = int(setting("EPOCH_IMAGES", "100000"))
EPOCHS = float(setting("EPOCHS", "2"))
BATCH = int(setting("BATCH", "64"))
LR = float(setting("LR", "1e-4"))
LAYER_DECAY = float(setting("LAYER_DECAY", "0.8"))
BALANCE = float(setting("BALANCE", "0.25"))  # 0 weighs every source equally, 1 by its size
COLOR = float(setting("COLOR", "0"))  # strength of the random brightness, contrast and saturation changes
MAX_MINUTES = float(setting("MAX_MINUTES", "150"))
INPUT = Path(setting("INPUT", "/kaggle/input"))
OUT = Path(setting("OUT", "/kaggle/working")) / setting("NAME", "")
SCRATCH = Path(setting("SCRATCH", "/tmp/pool"))
WORKERS = int(setting("WORKERS", "4"))
SEED = 13
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def near_duplicates(ours: pd.Series, theirs: pd.Series, max_distance: int = 4) -> np.ndarray:
    a, b = (np.array([int(h, 16) for h in hashes], dtype=np.uint64) for hashes in (ours, theirs.unique()))
    return np.concatenate([(np.bitwise_count(part[:, None] ^ b[None]) <= max_distance).any(1)
                           for part in np.array_split(a, len(a) // 500 + 1)])


def copy_inputs() -> None:
    """The input mount serves about 20 random reads per second, so training needs a local copy."""
    started = time.time()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    files = [*INPUT.rglob("train_*.bin"), next(INPUT.rglob("views.parquet"))]
    with ThreadPoolExecutor(len(files)) as pool:
        list(pool.map(lambda f: shutil.copyfile(f, SCRATCH / f.name), files))
    size = sum((SCRATCH / f.name).stat().st_size for f in files)
    print(f"copied {size / 1e9:.1f} GB in {time.time() - started:.0f}s", flush=True)


def launch() -> None:
    """One process per run, each with its own GPU."""
    copy_inputs()
    children = []
    for gpu, run in enumerate(RUNS.split(";")):
        settings = {f"CFX_{k}": v for k, v in (pair.split("=", 1) for pair in run.split(","))}
        env = os.environ | settings | {"CFX_RUNS": "", "CUDA_VISIBLE_DEVICES": str(gpu)}
        children.append(subprocess.Popen([sys.executable, __file__], env=env))
        time.sleep(20)  # each process rewrites the embedded modules when it starts
    if any([child.wait() for child in children]):
        raise SystemExit("a run failed")


def load_pool() -> pd.DataFrame:
    """All rendered parts without near-duplicates of benchmark images and without repeats."""
    pool = pd.concat([pd.read_parquet(p) for p in sorted(INPUT.rglob("train_*.index.parquet"))])
    pool["file"] = f"{SCRATCH}/" + pool["file"]
    images = pool.drop_duplicates("id")
    near = near_duplicates(images["dhash"], pd.read_parquet(next(INPUT.rglob("meta.parquet")), columns=["dhash"])["dhash"])
    print("near benchmark, dropped:", images[near].groupby("source").size().to_dict())
    keep = images[~near].drop_duplicates("dhash")["id"]
    print(f"kept {len(keep)} of {len(images)} images")
    return pool[pool["id"].isin(keep)].reset_index(drop=True)


def to_inputs(image: Image.Image, rng: random.Random | None) -> torch.Tensor:
    """(crops, 3, SIZE, SIZE) uint8. A training sample has one crop."""
    if GEOMETRY == "squash":
        tiles = [image.resize((SIZE, SIZE), Image.BICUBIC)]
    else:
        if min(image.size) < SIZE:
            scale = SIZE / min(image.size)
            image = image.resize([max(SIZE, round(s * scale)) for s in image.size], Image.BICUBIC)
        spots = [(rng.random(), rng.random())] if rng else [(0.5, 0.5), (0.0, 0.0), (1.0, 1.0)][:CROPS]
        tiles = [_crop(image, SIZE, SIZE, x, y) for x, y in spots]
    return torch.from_numpy(np.stack([np.asarray(t) for t in tiles]).copy()).permute(0, 3, 1, 2)


def recolor(image: Image.Image, rng: random.Random) -> Image.Image:
    """Photo-editor style changes, so that color grading does not tell the classes apart."""
    for enhancer in (ImageEnhance.Brightness, ImageEnhance.Contrast, ImageEnhance.Color) if COLOR else ():
        image = enhancer(image).enhance(rng.uniform(1 - COLOR, 1 + COLOR))
    return image


class Pool(Dataset):
    def __init__(self, frame: pd.DataFrame, train: bool) -> None:
        self.train = train
        self.files, self.handles = frame["file"].to_numpy(), {}
        self.offsets, self.sizes = frame["offset"].to_numpy(), frame["size"].to_numpy()
        self.labels = frame["label"].to_numpy()

    def __len__(self) -> int:
        return len(self.labels)

    def __getitem__(self, i: int) -> tuple[torch.Tensor, int, int]:
        name = self.files[i]
        if name not in self.handles:
            self.handles[name] = os.open(name, os.O_RDONLY)
        data = os.pread(self.handles[name], int(self.sizes[i]), int(self.offsets[i]))
        image, rng = Image.open(io.BytesIO(data)).convert("RGB"), None
        if self.train:
            rng = random.Random(torch.randint(2**62, (1,)).item())
            image = image.transpose(Image.FLIP_LEFT_RIGHT) if rng.random() < 0.5 else image
            image = recolor(image, rng) if rng.random() < 0.8 else image
        return to_inputs(image, rng), int(self.labels[i]), i


class Bench(Dataset):
    def __init__(self, path: Path) -> None:
        self.path, self.file = path, None
        source = pq.ParquetFile(path)
        self.index = source.read(columns=["id", "view"]).to_pandas()
        sizes = [source.metadata.row_group(g).num_rows for g in range(source.num_row_groups)]
        self.groups = [(g, r) for g, n in enumerate(sizes) for r in range(n)]
        self.cached: tuple[int, list[bytes]] = (-1, [])

    def __len__(self) -> int:
        return len(self.groups)

    def __getitem__(self, i: int) -> tuple[torch.Tensor, int, int]:
        if self.file is None:
            self.file = pq.ParquetFile(self.path)
        group, row = self.groups[i]
        if self.cached[0] != group:
            self.cached = (group, self.file.read_row_group(group, columns=["image"])["image"].to_pylist())
        return to_inputs(Image.open(io.BytesIO(self.cached[1][row])).convert("RGB"), None), 0, i


class Detector(torch.nn.Module):
    """Takes uint8 RGB, so normalization travels with the model."""

    def __init__(self) -> None:
        super().__init__()
        extra = {"img_size": SIZE} if ARCH.startswith("vit") else {}
        self.net = timm.create_model(ARCH, pretrained=True, num_classes=1, **extra)
        data = timm.data.resolve_model_data_config(self.net)
        self.mean, self.std = data["mean"], data["std"]

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x.float() / 255
        mean, std = (torch.tensor(v, device=x.device).view(1, 3, 1, 1) for v in (self.mean, self.std))
        return self.net((x - mean) / std).squeeze(-1)


@torch.no_grad()
def predict(model: torch.nn.Module, dataset: Dataset) -> np.ndarray:
    model.eval()
    logits = np.zeros(len(dataset), dtype=np.float32)
    for images, _, index in DataLoader(dataset, BATCH * 2 // (CROPS if GEOMETRY == "crop" else 1), num_workers=WORKERS):
        count, crops = images.shape[:2]
        with torch.autocast(DEVICE, torch.float16, enabled=DEVICE == "cuda"):
            out = model(images.flatten(0, 1).to(DEVICE, non_blocking=True))
        logits[index.numpy()] = out.float().view(count, crops).mean(1).cpu().numpy()
    model.train()
    return logits


def sample_weights(frame: pd.DataFrame) -> torch.Tensor:
    """Half real, half AI. Inside a class BALANCE keeps the large sources from dominating."""
    source = frame["source"].str.replace(r"^pd12m.*", "pd12m", regex=True)  # hundreds of museums: one stratum
    stratum = source + "/" + frame["generator"].where(source != "commfor", "")  # same for its many small models
    size = stratum.map(stratum.value_counts())
    weight = size ** (BALANCE - 1)
    weight = weight / weight.groupby(frame["label"]).transform("sum")
    return torch.tensor(weight.to_numpy(), dtype=torch.double)


def fit_temperature(logits: np.ndarray, labels: np.ndarray) -> tuple[float, float]:
    """Platt scaling (scale and bias) on validation logits."""
    x, y = torch.tensor(logits, dtype=torch.double), torch.tensor(labels, dtype=torch.double)
    params = torch.tensor([1.0, 0.0], dtype=torch.double, requires_grad=True)
    optimizer = torch.optim.LBFGS([params], max_iter=100)

    def closure() -> torch.Tensor:
        optimizer.zero_grad()
        loss = F.binary_cross_entropy_with_logits(x * params[0] + params[1], y)
        loss.backward()
        return loss

    optimizer.step(closure)
    return float(params[0]), float(params[1])


def main() -> None:
    random.seed(SEED), np.random.seed(SEED), torch.manual_seed(SEED)
    started = time.time()
    pool = load_pool()
    train_frame, val_frame = (pool[pool["validation"] == v].reset_index(drop=True) for v in (False, True))
    print(f"train {len(train_frame)} val {len(val_frame)} load {time.time() - started:.0f}s")
    weights = sample_weights(train_frame)
    share = train_frame.assign(share=weights.numpy() / 2, source=train_frame["source"].str.split("-").str[0])
    print(share.groupby(["label", "source"])["share"].agg(["size", "sum"]).round(3).to_string(), flush=True)

    core = Detector().to(DEVICE)
    groups = param_groups_layer_decay(core.net, weight_decay=0.05, layer_decay=LAYER_DECAY)
    for group in groups:
        group["lr"] = LR * group.get("lr_scale", 1.0)
    optimizer = torch.optim.AdamW(groups, lr=LR)
    total = max(1, int(EPOCH_IMAGES * EPOCHS / BATCH))
    schedule = torch.optim.lr_scheduler.LambdaLR(
        optimizer, lambda s: min(1.0, (s + 1) / (0.05 * total + 1)) * (0.02 + 0.98 * 0.5 * (1 + math.cos(math.pi * min(1, s / total)))))
    scaler = torch.amp.GradScaler(DEVICE, enabled=DEVICE == "cuda")
    sampler = WeightedRandomSampler(weights, total * BATCH, replacement=True)
    loader = DataLoader(Pool(train_frame, True), BATCH, sampler=sampler, num_workers=WORKERS, drop_last=True,
                        pin_memory=True, persistent_workers=True, prefetch_factor=4)

    best, state, history, running, begun = -1.0, None, [], 0.0, time.time()
    every = max(1, total // 5)
    for step, (images, labels, _) in enumerate(loader, 1):
        with torch.autocast(DEVICE, torch.float16, enabled=DEVICE == "cuda"):
            logits = core(images.squeeze(1).to(DEVICE, non_blocking=True))
        loss = F.binary_cross_entropy_with_logits(logits.float(), labels.to(DEVICE).float() * 0.96 + 0.02)
        optimizer.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(core.parameters(), 1.0)
        scaler.step(optimizer)
        scaler.update()
        schedule.step()
        running += loss.item()
        out_of_time = (time.time() - started) / 60 > MAX_MINUTES
        if step % 100 == 0:
            print(f"{setting('NAME', 'model')} {step}/{total} loss {running / 100:.4f} {step * BATCH / (time.time() - begun):.0f} img/s", flush=True)
            running = 0.0
        if step % every == 0 or step == total or out_of_time:
            auroc = float(roc_auc_score(val_frame["label"], predict(core, Pool(val_frame, False))))
            history.append({"step": step, "val_auroc": auroc})
            print(setting("NAME", "model"), history[-1], flush=True)
            if auroc > best:
                best, state = auroc, {k: v.detach().cpu().clone() for k, v in core.net.state_dict().items()}
        if out_of_time:
            print("time limit reached")
            break

    core.net.load_state_dict(state)
    val_logits = predict(core, Pool(val_frame, False))
    scale, bias = fit_temperature(val_logits, val_frame["label"].to_numpy())
    OUT.mkdir(parents=True, exist_ok=True)
    save_file({k: v.half() if v.is_floating_point() else v for k, v in state.items()}, OUT / "model.safetensors")
    config = {"architecture": ARCH.split(".")[0], "image_size": SIZE, "geometry": GEOMETRY, "crops": CROPS if GEOMETRY == "crop" else 1,
              "mean": core.mean, "std": core.std, "logit_scale": scale, "logit_bias": bias, "labels": ["real", "ai"]}
    (OUT / "config.json").write_text(json.dumps(config, indent=2))
    name = setting("NAME", "model")

    def probability(logits: np.ndarray) -> np.ndarray:
        return 1 / (1 + np.exp(-(logits * scale + bias)))

    val_frame.drop(columns=["file", "offset", "size"]).assign(**{f"p_{name}": probability(val_logits)}).to_parquet(OUT / "val_scores.parquet")
    (OUT / "metrics.json").write_text(json.dumps({"val_auroc": best, "history": history, "train": len(train_frame), "scale": scale,
                                                  "bias": bias, "env": {k: v for k, v in os.environ.items() if k.startswith("CFX_")}}, indent=1))
    bench = Bench(SCRATCH / "views.parquet")
    bench.index[f"p_{name}"] = probability(predict(core, bench))
    bench.index.to_parquet(OUT / "bench_scores.parquet")
    print(f"done in {(time.time() - started) / 60:.0f} min, best val AUROC {best:.4f}")


if __name__ == "__main__":
    launch() if RUNS else main()
