"""Score the image benchmark with sienna-image v1.0, Smaug and Community Forensics (push with `gpu with:../views.py`)."""

import hashlib
import io
import json
import math
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from itertools import batched, islice
from pathlib import Path
from time import perf_counter
from typing import Any

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image, ImageOps

from views import VIEWS, make_view

LITMUS = "cogniflex/sienna-image", "81e0351585d8dbd9028aeb2562d0efeb71d282bf"
SMAUG = "abacusai/Smaug-AI-Image-Detector", "c7c95951e04a87b884a4ad479401b1128c3903bd"
COMMFOR = "OwensLab/commfor-model-384", "6076002bf0d9dd37537f965ee2f06f826c333b61"
YUNET = "opencv/face_detection_yunet", "3cc26e7f1014a5ee5d74a42acee58bafc9d0a310"
YUNET_FILE = "face_detection_yunet_2023mar.onnx"

OUTPUT = Path("/kaggle/working")
DETECTORS = tuple(os.getenv("CFX_DETECTORS", "litmus,smaug,commfor,yunet").split(","))
SMAUG_SHARE = float(os.getenv("CFX_SMAUG_SHARE", "0.25"))
SCHEMA = pa.schema([
    ("id", pa.string()), ("view", pa.string()), ("p_litmus", pa.float32()),
    ("p_smaug", pa.float32()), ("p_commfor", pa.float32()), ("haar_face", pa.bool_()),
    ("p_general", pa.float32()), ("p_faces", pa.float32()), ("face_yunet", pa.float32()),
])
EMPTY: dict[str, Any] = {"litmus": (math.nan, math.nan), "commfor": math.nan, "smaug": math.nan}
LOCAL = threading.local()
BATCH = 32
FLUSH = 2048


@dataclass
class Sample:
    row_id: str
    view: str
    face_yunet: float
    haar_face: bool | None = None
    litmus: Any = None
    smaug: Any = None
    commfor: Any = None
    yunet_seconds: float = 0.0


def wanted(detector: str, row_id: str, view: str, robust: bool) -> bool:
    """Smaug is slow, so it scores `norm` for a fixed share of rows and `norm` + `web` for robust rows."""
    if detector not in DETECTORS:
        return False
    if detector != "smaug":
        return True
    in_share = int(hashlib.md5(f"smaug:{row_id}".encode()).hexdigest(), 16) % 1000 < SMAUG_SHARE * 1000
    return view == "norm" and (robust or in_share or row_id.startswith("fresh")) or view == "web" and robust


def smaug_crops(data: bytes) -> list[Image.Image]:
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    short = min(image.size)
    if short > 576:
        image = image.resize(tuple(round(d * (576 / short)) for d in image.size), Image.LANCZOS)
    elif short < 528:
        image = image.resize(tuple(math.ceil(d * (528 / short)) for d in image.size), Image.BICUBIC)

    w, h = image.size
    x, y = (w - 528) // 2, (h - 528) // 2
    offsets = [(0, y), (x, y), (w - 528, y)] if w >= h else [(x, 0), (x, y), (x, h - 528)]
    return [image.crop((left, top, left + 528, top + 528)) for left, top in offsets]


def decode(data: bytes) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Invalid image")
    return image


def yunet_area(data: bytes, path: str) -> float:
    image = decode(data)
    h, w = image.shape[:2]
    if not hasattr(LOCAL, "yunet"):
        LOCAL.yunet = cv2.FaceDetectorYN.create(path, "", (w, h), 0.8)
    LOCAL.yunet.setInputSize((w, h))
    _, faces = LOCAL.yunet.detect(image)
    if faces is None:
        return 0.0
    return float((faces[:, 2] * faces[:, 3]).max() / (w * h))


def haar(image: np.ndarray) -> bool:
    if not hasattr(LOCAL, "haar"):
        LOCAL.haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return len(LOCAL.haar.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30))) > 0


def prepare(row: dict, views: list[str], yunet_path: str, litmus: Callable, commfor: Callable) -> list[Sample]:
    row_id, raw, robust = row["id"], row["image"], row.get("robust") is True
    norm = None
    area = math.nan
    yunet_seconds = 0.0
    try:
        norm = make_view(raw, row_id, "norm")
        if "yunet" in DETECTORS:
            start = perf_counter()
            try:
                area = yunet_area(norm, yunet_path)
            finally:
                yunet_seconds = perf_counter() - start
    except Exception:
        pass

    samples = []
    for view in views:
        sample = Sample(row_id, view, area)
        samples.append(sample)
        try:
            data = norm if view == "norm" else make_view(raw, row_id, view)
            if data is None:
                continue
        except Exception:
            continue

        try:
            if wanted("litmus", row_id, view, robust):
                image = decode(data)
                sample.litmus = litmus(Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)))
                sample.haar_face = haar(image)
        except Exception:
            pass
        try:
            if wanted("commfor", row_id, view, robust):
                sample.commfor = commfor(Image.open(io.BytesIO(data)).convert("RGB"))
        except Exception:
            pass
        try:
            if wanted("smaug", row_id, view, robust):
                sample.smaug = smaug_crops(data)
        except Exception:
            pass
    samples[0].yunet_seconds = yunet_seconds
    return samples


def download(repo: tuple[str, str], filename: str) -> str:
    from huggingface_hub import hf_hub_download

    return hf_hub_download(repo[0], filename, revision=repo[1])


def load_models() -> tuple[Callable, dict[str, Callable]]:
    import timm
    import torch
    from huggingface_hub import snapshot_download
    from safetensors.torch import load_file
    from sentence_transformers import SentenceTransformer
    from torchvision import models, transforms as T

    torch.set_num_threads(1 if torch.cuda.is_available() else os.cpu_count() or 1)
    torch.set_num_interop_threads(1)
    if "smaug" in DETECTORS and torch.cuda.device_count() < 2:
        raise RuntimeError("Smaug needs two GPUs")
    device = "cuda:1" if torch.cuda.device_count() > 1 else "cpu"

    normalize = T.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])
    litmus_transform = T.Compose([T.Resize((224, 224)), T.ToTensor(), normalize])
    # Community-Forensics ee5b71d43db0f3779e1edd64ee927b13f2dd6ad4, dataloader.py
    commfor_transform = T.Compose([T.Resize(440), T.CenterCrop(384), T.ToTensor(), normalize])
    yunet_path = download(YUNET, YUNET_FILE)

    resnets = []
    for name in ("general", "faces"):
        model = models.resnet18(weights=None, num_classes=2)
        model.load_state_dict(torch.load(download(LITMUS, name + ".pth"), map_location="cpu", weights_only=True))
        resnets.append(model.eval().to(device))

    preprocess = partial(prepare, yunet_path=yunet_path, litmus=litmus_transform, commfor=commfor_transform)

    @torch.inference_mode()
    def score_litmus(inputs: list[Any]) -> list[tuple[float, float]]:
        batch = torch.stack(inputs).to(device)
        scores = [model(batch).softmax(dim=1)[:, 1] for model in resnets]
        return torch.stack(scores, dim=1).tolist()

    scorers: dict[str, Callable] = {"litmus": score_litmus}
    if "commfor" not in DETECTORS and "smaug" not in DETECTORS:
        return preprocess, scorers

    vit = timm.create_model("vit_small_patch16_384.augreg_in21k_ft_in1k", pretrained=False, num_classes=1)
    state = load_file(download(COMMFOR, "model.safetensors"))
    vit.load_state_dict({k.removeprefix("vit."): v for k, v in state.items()})
    del state
    vit.eval().to(device)

    use_half = None

    @torch.inference_mode()
    def score_commfor(inputs: list[Any]) -> list[float]:
        nonlocal use_half
        batch = torch.stack(inputs).to(device)
        if use_half is False:
            return vit(batch).flatten().sigmoid().tolist()
        with torch.autocast("cuda", dtype=torch.float16):
            scores = vit(batch).flatten().float().sigmoid()
        if use_half is None:
            reference = vit(batch).flatten().sigmoid()
            use_half = bool(torch.allclose(scores, reference, atol=0.001, rtol=0))
            print("CommFor FP16:", use_half, flush=True)
            return reference.tolist()
        return scores.tolist()

    scorers["commfor"] = score_commfor
    if "smaug" not in DETECTORS:
        return preprocess, scorers

    path = snapshot_download(SMAUG[0], revision=SMAUG[1], ignore_patterns="*.py")
    # T4 lacks native BF16 and Smaug is unstable in FP16.
    smaugs = [SentenceTransformer(
        path, device=f"cuda:{gpu}", local_files_only=True, trust_remote_code=False,
        config_kwargs={"audio_config": None}, model_kwargs={"torch_dtype": torch.float32},
    ) for gpu in (0, 1)]
    for smaug in smaugs:
        processor = smaug[0].processor.image_processor
        processor.max_soft_tokens = processor.image_seq_length = 140
    split = ThreadPoolExecutor(2)

    @torch.inference_mode()
    def smaug_logits(smaug: Any, group: list[list[Image.Image]]) -> list[float]:
        crops = [{"image": crop} for item in group for crop in item]
        logits = smaug.encode(crops, batch_size=12, convert_to_tensor=True, show_progress_bar=False)
        return logits.float().view(len(group), 3).mean(dim=1).sigmoid().tolist()

    def score_smaug(inputs: list[list[Image.Image]]) -> list[float]:
        half = (len(inputs) + 1) // 2
        jobs = [split.submit(smaug_logits, model, part) for model, part in zip(smaugs, (inputs[:half], inputs[half:])) if part]
        return [score for job in jobs for score in job.result()]

    return preprocess, scorers | {"smaug": score_smaug}


def views_from_env(key: str, default: str) -> list[str]:
    names = [name.strip() for name in os.getenv(key, default).split(",") if name.strip()]
    if set(names) - set(VIEWS):
        raise ValueError(f"Unknown views in {key}")
    return names


def rows() -> Iterator[tuple[dict, list[str]]]:
    root = Path(os.getenv("CFX_BENCH_DIR", "/kaggle/input"))
    paths = sorted(root.rglob("*.parquet"))
    if not paths:
        raise FileNotFoundError(f"No parquet files under {root}")

    base = views_from_env("CFX_VIEWS", "raw,norm")
    robust = views_from_env("CFX_ROBUST_VIEWS", "jpeg75,jpeg50,half,crop,screenshot,web")
    for path in paths:
        parquet = pq.ParquetFile(path)
        columns = ["id", "image"]
        if "robust" in parquet.schema_arrow.names:
            columns.append("robust")
        for batch in parquet.iter_batches(batch_size=16, columns=columns, use_threads=False):
            for row in batch.to_pylist():
                names = base + robust if row.get("robust") is True else base
                yield row, list(dict.fromkeys(names))


def score(name: str, model: Callable, samples: list[Sample]) -> tuple[list[Any], float]:
    start = perf_counter()
    failed = EMPTY[name]
    results = [failed] * len(samples)
    valid = [i for i, sample in enumerate(samples) if getattr(sample, name) is not None]

    def predict(indices: list[int]) -> None:
        try:
            values = model([getattr(samples[i], name) for i in indices])
            if len(values) != len(indices):
                raise ValueError("Unexpected batch length")
            for i, value in zip(indices, values):
                results[i] = value
            return
        except Exception as error:
            if len(indices) == 1:
                print(name, "failed:", type(error).__name__, flush=True)
                return
        mid = len(indices) // 2
        predict(indices[:mid])
        predict(indices[mid:])

    for indices in batched(valid, BATCH):
        predict(list(indices))
    return results, perf_counter() - start


def records(samples: list[Sample], scores: dict[str, list[Any]]) -> Iterator[dict]:
    for i, sample in enumerate(samples):
        general, faces = scores["litmus"][i]
        routed = math.nan
        if sample.haar_face is not None:
            routed = faces if sample.haar_face else general
        yield {
            "id": sample.row_id, "view": sample.view, "haar_face": sample.haar_face,
            "face_yunet": sample.face_yunet, "p_general": general, "p_faces": faces,
            "p_litmus": routed, "p_smaug": scores["smaug"][i], "p_commfor": scores["commfor"][i],
        }


def write_table(table: pa.Table, path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    pq.write_table(table, tmp)
    tmp.replace(path)


def run(output: Path, load: Callable = load_models) -> None:
    parts = output / "score_parts"
    parts.mkdir(parents=True, exist_ok=True)
    files = sorted(parts.glob("*.parquet"))
    done = {}
    seconds = dict.fromkeys(DETECTORS, 0.0)
    for path in files:
        table = pq.read_table(path)
        for key, value in json.loads(table.schema.metadata[b"seconds"]).items():
            seconds[key] += value
        for row in table.to_pylist():
            done[row["id"], row["view"]] = row

    requested = {}
    limit = int(os.environ["CFX_LIMIT"]) if "CFX_LIMIT" in os.environ else None

    def pending() -> Iterator[tuple[dict, list[str]]]:
        for row, names in islice(rows(), limit):
            missing = []
            for name in names:
                key = row["id"], name
                if key in requested:
                    raise ValueError("Duplicate benchmark id")
                requested[key] = row.get("robust") is True
                if key not in done:
                    missing.append(name)
            if missing:
                yield row, missing

    def flush() -> None:
        table = pa.Table.from_pylist(buffer, schema=SCHEMA)
        path = parts / f"{len(files):06d}.parquet"
        write_table(table.replace_schema_metadata({"seconds": json.dumps(elapsed)}), path)
        files.append(path)
        for key in elapsed:
            seconds[key] += elapsed[key]
            elapsed[key] = 0.0
        for row in buffer:
            done[row["id"], row["view"]] = row
        buffer.clear()
        print(len(done), "views saved", {k: round(v) for k, v in seconds.items()}, flush=True)

    buffer = []
    elapsed = dict.fromkeys(DETECTORS, 0.0)
    batches = batched(pending(), 16)
    group = next(batches, ())
    if group:
        preprocess, models = load()
        models = {name: model for name, model in models.items() if name in DETECTORS}
        with ThreadPoolExecutor(4) as cpu, ThreadPoolExecutor(2) as gpu:
            jobs = [cpu.submit(preprocess, *item) for item in group]
            while jobs:
                samples = [sample for job in jobs for sample in job.result()]
                if "yunet" in elapsed:
                    elapsed["yunet"] += sum(sample.yunet_seconds for sample in samples)
                futures = {name: gpu.submit(score, name, model, samples) for name, model in models.items()}
                jobs = [cpu.submit(preprocess, *item) for item in next(batches, ())]
                scores = {name: [empty] * len(samples) for name, empty in EMPTY.items()}
                for name, future in futures.items():
                    scores[name], duration = future.result()
                    elapsed[name] += duration
                buffer.extend(records(samples, scores))
                if len(buffer) >= FLUSH:
                    flush()
        if buffer:
            flush()

    result = pa.Table.from_pylist([done[key] for key in requested], schema=SCHEMA)
    write_table(result, output / "scores.parquet")
    timing = {}
    for name in DETECTORS:
        column = "face_yunet" if name == "yunet" else "p_" + name
        values = {key: done[key][column] for key, robust in requested.items() if wanted(name, *key, robust)}
        history = {key: row[column] for key, row in done.items()}
        if name == "yunet":
            values = {key[0]: value for key, value in values.items()}
            history = {key[0]: value for key, value in history.items()}
        failed = sum(not math.isfinite(value) for value in values.values())
        successful = sum(math.isfinite(value) for value in history.values())
        timing[name] = {
            "images": len(values), "failed": failed, "seconds": seconds[name], "timed_images": successful,
            "images_per_second": successful / seconds[name] if seconds[name] else 0,
        }
    (output / "timing.json").write_text(json.dumps(timing, indent=2))


def main() -> None:
    cv2.setNumThreads(1)
    subprocess.run([
        sys.executable, "-m", "pip", "install", "-q", "sentence-transformers[image]==6.1.0",
        "transformers==5.20.0", "timm==1.0.32",
    ], check=True)
    run(OUTPUT)


if __name__ == "__main__":
    main()
