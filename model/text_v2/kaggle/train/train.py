"""Fine-tune the Cogniflex text detector on the v2 mix (Kaggle, 2x T4).

The model keeps the production layout (`roberta` encoder attribute + 768-256-2 head), so the
inference service loads it unchanged for any encoder: the architecture comes from config.json.
The fitted temperature is folded into the last linear layer, so softmax output is calibrated.
"""

from collections.abc import Callable
import hashlib
import json
import math
import os
import random
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from safetensors.torch import save_file
from sklearn.metrics import roc_auc_score
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModel, AutoTokenizer, PreTrainedTokenizerBase, get_linear_schedule_with_warmup

CONFIG = {
    "base": os.environ.get("CFX_BASE", "FacebookAI/roberta-base"),
    "max_length": 512,
    "batch_size": 32,
    "lr": 2e-5,
    "epochs": float(os.environ.get("CFX_EPOCHS", "2")),
    "warmup": 0.06,
    "weight_decay": 0.01,
    "crop_prob": 0.5,
    "crop_words": (40, 320),
    "mixed_cap": 15000,
    "single_cap": int(os.environ.get("CFX_SINGLE_CAP", "6000")),
    "fresh_repeat": 3,
    "eval_every": int(os.environ.get("CFX_EVAL_EVERY", "1500")),
    "seed": 13,
}

INPUT = Path("/kaggle/input")
OUT = Path("/kaggle/working")
HIDDEN_RE = re.compile("[​‌‍⁠﻿­]")
RAID_BASE_MODELS = {"gpt2", "mpt", "mistral", "gpt3", "cohere"}
# formatting/noise attacks exist only on the AI side of RAID and would teach "noisy text = AI"
RAID_ATTACKS = {"none", "paraphrase", "synonym"}


def find(name: str) -> Path:
    return next(INPUT.rglob(name))


def bucket(key: str) -> float:
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def normalize(text: str) -> str:
    """Must match TextDetector.predict_text: layout is flattened because human corpora lost
    their paragraph breaks while AI corpora kept them, which taught the model a layout shortcut."""
    return " ".join(HIDDEN_RE.sub("", str(text)).split())


def split_of(b: float) -> str:
    return "train" if b < 0.8 else "val" if b < 0.85 else "bench"


def load_mix() -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(CONFIG["seed"])
    frames: list[pd.DataFrame] = []

    pool = pd.read_parquet(find("pool_human.parquet"))
    pool_stratum = pool["source"].where(pool["source"] != "raid", "raid:" + pool["domain"])
    frames.append(pd.DataFrame({"text": pool["text"], "label": 0, "source": pool["source"], "stratum": pool_stratum, "generator": "human", "bucket": pool["bucket"]}))

    try:
        human2 = pd.read_parquet(find("human2.parquet"))
        frames.append(pd.DataFrame({"text": human2["text"], "label": 0, "source": human2["source"], "stratum": human2["source"], "generator": "human", "bucket": human2["bucket"]}))
    except StopIteration:
        print("no human2.parquet attached")

    raid_ai = pd.read_parquet(find("raid_ai.parquet"))
    raid_ai = raid_ai[raid_ai["attack"].isin(RAID_ATTACKS)]
    # base (non-chat) models mostly produce degenerate text; keep a third of them
    base = raid_ai["model"].isin(RAID_BASE_MODELS)
    raid_ai = pd.concat([raid_ai[~base], raid_ai[base].sample(frac=0.33, random_state=CONFIG["seed"])])
    frames.append(pd.DataFrame({"text": raid_ai["generation"], "label": 1, "source": "raid", "stratum": "raid:" + raid_ai["domain"], "generator": raid_ai["model"], "bucket": raid_ai["bucket"]}))

    extra = pd.read_parquet(find("train_extra.parquet"))
    frames.append(extra[["text", "label", "source", "generator", "bucket"]].assign(stratum=extra["source"]))

    try:
        fresh = pd.read_parquet(find("fresh_train.parquet"))
    except StopIteration:
        print("no fresh_train.parquet attached")
        fresh = pd.DataFrame({"text": [], "model": [], "job_id": [], "source_doc_id": [], "domain": []})
    # fresh texts share the stratum of the human document whose title prompted them
    doc_source = fresh["source_doc_id"].fillna("").str.split(":").str[0] if len(fresh) else pd.Series(dtype=str)
    fresh_stratum = doc_source.where(doc_source != "raid", "raid:" + fresh.get("domain", pd.Series(dtype=str)))
    fresh_bucket = fresh["job_id"].map(lambda k: 0.0 if bucket(k) < 0.9 else 0.82)
    frames.append(pd.DataFrame({"text": fresh["text"], "label": 1, "source": "fresh", "stratum": fresh_stratum, "generator": fresh["model"], "bucket": fresh_bucket}))

    data = pd.concat(frames, ignore_index=True).dropna(subset=["text"])
    data["text"] = data["text"].map(normalize)
    data = data[data["text"].str.split().str.len() >= 20].drop_duplicates("text")
    data["split"] = data["bucket"].map(split_of)

    train = data[data["split"] == "train"]
    val = data[data["split"] == "val"]

    # AI rows never outnumber human rows within a stratum, so corpus or prompt style carries no
    # label information. Fresh generations fill the AI budget first, older corpora fill the rest.
    parts: list[pd.DataFrame] = []
    for _, group in train.groupby("stratum"):
        humans = group[group["label"] == 0]
        ais = group[group["label"] == 1]
        fresh_ai = pd.concat([ais[ais["source"] == "fresh"]] * CONFIG["fresh_repeat"])
        other_ai = ais[ais["source"] != "fresh"].sample(frac=1, random_state=CONFIG["seed"])

        if len(humans) == 0:
            parts.append(pd.concat([fresh_ai, other_ai]).head(CONFIG["single_cap"]))
            continue

        humans = humans.sample(min(len(humans), CONFIG["mixed_cap"] if len(ais) else CONFIG["single_cap"]), random_state=CONFIG["seed"])
        budget = len(humans)
        parts += [humans, fresh_ai.head(budget), other_ai.head(max(0, budget - len(fresh_ai)))]
    train = pd.concat(parts, ignore_index=True)
    train = train.sample(frac=1, random_state=int(rng.integers(1e9))).reset_index(drop=True)

    val = val.sample(min(len(val), 6000), random_state=CONFIG["seed"]).reset_index(drop=True)
    return train, val


def crop(text: str, rng: random.Random) -> str:
    words = text.split(" ")
    low, high = CONFIG["crop_words"]
    if len(words) <= low or rng.random() > CONFIG["crop_prob"]:
        return text
    size = rng.randint(low, min(high, len(words)))
    start = rng.randint(0, len(words) - size)
    return " ".join(words[start : start + size])


class TextDataset(Dataset):
    def __init__(self, frame: pd.DataFrame, augment: bool) -> None:
        self.texts = frame["text"].tolist()
        self.labels = frame["label"].astype(int).tolist()
        self.augment = augment
        self.rng = random.Random(CONFIG["seed"])

    def __len__(self) -> int:
        return len(self.texts)

    def __getitem__(self, index: int) -> tuple[str, int]:
        text = self.texts[index]
        return (crop(text, self.rng) if self.augment else text), self.labels[index]


class RoBERTaDetector(nn.Module):
    def __init__(self, base: str, dropout_rate: float = 0.3) -> None:
        super().__init__()
        self.roberta = AutoModel.from_pretrained(base, dtype=torch.float32)
        hidden_size = self.roberta.config.hidden_size
        self.classifier = nn.Sequential(
            nn.Dropout(dropout_rate),
            nn.Linear(hidden_size, 256),
            nn.ReLU(),
            nn.Dropout(dropout_rate),
            nn.Linear(256, 2),
        )

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        output = self.roberta(input_ids=input_ids, attention_mask=attention_mask)
        return self.classifier(output.last_hidden_state[:, 0, :])


def make_collate(tokenizer: PreTrainedTokenizerBase) -> Callable[[list[tuple[str, int]]], dict[str, torch.Tensor]]:
    def collate(batch: list[tuple[str, int]]) -> dict[str, torch.Tensor]:
        texts, labels = zip(*batch)
        enc = tokenizer(list(texts), truncation=True, padding=True, max_length=CONFIG["max_length"], return_tensors="pt")
        return {"input_ids": enc["input_ids"], "attention_mask": enc["attention_mask"], "labels": torch.tensor(labels)}

    return collate


def predict_logits(model: nn.Module, tokenizer: PreTrainedTokenizerBase, texts: list[str], batch_size: int = 64) -> np.ndarray:
    model.eval()
    order = np.argsort([len(t) for t in texts])
    logits = np.zeros((len(texts), 2), dtype=np.float32)

    with torch.no_grad():
        for start in range(0, len(texts), batch_size):
            idx = order[start : start + batch_size]
            enc = tokenizer([texts[i] for i in idx], truncation=True, padding=True, max_length=CONFIG["max_length"], return_tensors="pt")
            with torch.autocast("cuda", dtype=torch.float16):
                out = model(enc["input_ids"].cuda(), enc["attention_mask"].cuda())
            logits[idx] = out.float().cpu().numpy()

    model.train()
    return logits


def ai_margin(logits: np.ndarray) -> np.ndarray:
    return logits[:, 1] - logits[:, 0]


def fit_temperature(labels: np.ndarray, margin: np.ndarray) -> float:
    best, best_loss = 1.0, math.inf
    for t in np.exp(np.linspace(math.log(0.1), math.log(20), 500)):
        p = np.clip(1 / (1 + np.exp(-margin / t)), 1e-7, 1 - 1e-7)
        loss = -np.mean(labels * np.log(p) + (1 - labels) * np.log(1 - p))
        if loss < best_loss:
            best, best_loss = float(t), loss
    return best


def score_bench(model: nn.Module, tokenizer: PreTrainedTokenizerBase) -> None:
    try:
        path = find("bench.parquet")
    except StopIteration:
        print("no bench.parquet attached, skipping")
        return

    bench = pd.read_parquet(path)
    start = time.time()
    margin = ai_margin(predict_logits(model, tokenizer, [normalize(t) for t in bench["text"]]))
    print(f"bench scored {len(bench)} in {time.time() - start:.0f}s")
    pd.DataFrame({"row_id": bench["row_id"], "p_ai": 1 / (1 + np.exp(-margin))}).to_parquet(OUT / "bench_scores.parquet", index=False)


def main() -> None:
    random.seed(CONFIG["seed"])
    np.random.seed(CONFIG["seed"])
    torch.manual_seed(CONFIG["seed"])

    train, val = load_mix()
    print("train", len(train), train.groupby(["source", "label"]).size().to_dict())
    print("val", len(val), val.groupby(["source", "label"]).size().to_dict())

    tokenizer = AutoTokenizer.from_pretrained(CONFIG["base"])
    model = RoBERTaDetector(CONFIG["base"]).cuda()
    parallel = nn.DataParallel(model) if torch.cuda.device_count() > 1 else model

    loader = DataLoader(TextDataset(train, augment=True), batch_size=CONFIG["batch_size"], shuffle=True, num_workers=3, collate_fn=make_collate(tokenizer), drop_last=True)
    total_steps = int(len(loader) * CONFIG["epochs"])

    no_decay = ("bias", "LayerNorm.weight", "layernorm", "norm.weight")
    groups = [
        {"params": [p for n, p in model.named_parameters() if not any(k in n for k in no_decay)], "weight_decay": CONFIG["weight_decay"]},
        {"params": [p for n, p in model.named_parameters() if any(k in n for k in no_decay)], "weight_decay": 0.0},
    ]
    optimizer = torch.optim.AdamW(groups, lr=CONFIG["lr"])
    scheduler = get_linear_schedule_with_warmup(optimizer, int(total_steps * CONFIG["warmup"]), total_steps)
    scaler = torch.amp.GradScaler()
    counts = train["label"].value_counts().reindex([0, 1]).to_numpy()
    criterion = nn.CrossEntropyLoss(weight=torch.tensor(len(train) / (2 * counts), dtype=torch.float).cuda())

    val_texts = val["text"].tolist()
    val_labels = val["label"].to_numpy()
    best_auc, best_state, step = -1.0, None, 0
    history: list[dict] = []
    start = time.time()

    def evaluate() -> None:
        nonlocal best_auc, best_state
        margin = ai_margin(predict_logits(model, tokenizer, val_texts))
        auc = roc_auc_score(val_labels, margin)
        history.append({"step": step, "val_auroc": auc, "minutes": (time.time() - start) / 60})
        print(f"step {step}/{total_steps} val_auroc={auc:.4f} {(time.time() - start) / 60:.1f} min", flush=True)
        if auc > best_auc:
            best_auc = auc
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    model.train()
    done = False
    while not done:
        for batch in loader:
            with torch.autocast("cuda", dtype=torch.float16):
                logits = parallel(batch["input_ids"].cuda(), batch["attention_mask"].cuda())
                loss = criterion(logits.float(), batch["labels"].cuda())

            optimizer.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            step += 1

            if step % 200 == 0:
                print(f"step {step} loss={loss.item():.4f}", flush=True)
            if step % CONFIG["eval_every"] == 0:
                evaluate()
            if step >= total_steps:
                done = True
                break

    evaluate()
    model.load_state_dict(best_state)

    margin = ai_margin(predict_logits(model, tokenizer, val_texts))
    temperature = fit_temperature(val_labels, margin)
    print(f"best val_auroc={best_auc:.4f} temperature={temperature:.3f}")

    # softmax(z / T) == softmax of the last layer with weight and bias divided by T
    with torch.no_grad():
        model.classifier[-1].weight.div_(temperature)
        model.classifier[-1].bias.div_(temperature)

    export = OUT / "model"
    export.mkdir(exist_ok=True)
    save_file({k: v.contiguous() for k, v in model.state_dict().items()}, export / "model.safetensors")
    model.roberta.config.save_pretrained(export)
    tokenizer.save_pretrained(export)
    (export / "train_meta.json").write_text(json.dumps({"config": CONFIG, "best_val_auroc": best_auc, "temperature": temperature, "history": history, "train_rows": len(train)}, indent=2))

    val_scores = 1 / (1 + np.exp(-ai_margin(predict_logits(model, tokenizer, val_texts))))
    val.assign(p_ai=val_scores).drop(columns=["text"]).to_parquet(OUT / "val_scores.parquet", index=False)
    score_bench(model, tokenizer)


if __name__ == "__main__":
    main()
