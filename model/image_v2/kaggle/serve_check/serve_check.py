"""Score the original benchmark files with the detector code of the inference service, on CPU.

Embed inference/src/cogniflex_inference/detectors/photo.py with `with:` and attach the benchmark and the training kernel.
CFX_MODEL is the run's folder name, CFX_SHARD "i/n" splits the rows over several kernels.
"""

import multiprocessing
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "timm"], check=True)

import pandas as pd
import pyarrow.parquet as pq
import torch

from photo import PhotoDetector

INPUT, OUT = Path("/kaggle/input"), Path("/kaggle/working")
MODEL = os.environ["CFX_MODEL"]
SHARD, SHARDS = map(int, os.environ.get("CFX_SHARD", "0/1").split("/"))
detector: PhotoDetector


def load() -> None:
    global detector
    torch.set_num_threads(1)
    folder = next(p.parent for p in INPUT.rglob("config.json") if p.parent.name == MODEL)
    detector = PhotoDetector(str(folder / "model.safetensors"), str(folder / "config.json"))


def score(item: tuple[str, bytes]) -> dict:
    started = time.perf_counter()
    try:
        probability, error = detector.ai_probability(item[1]), ""
    except Exception as failure:
        probability, error = None, repr(failure)[:100]
    return {"id": item[0], "view": "raw", f"p_{MODEL}": probability, "error": error, "seconds": time.perf_counter() - started}


def batches() -> Iterator[list[tuple[str, bytes]]]:
    number = 0
    for path in sorted(INPUT.rglob("bench_*.parquet")):
        if "image" not in pq.read_schema(path).names:
            continue
        for batch in pq.ParquetFile(path).iter_batches(64, columns=["id", "image"]):
            number += 1
            if number % SHARDS == SHARD:
                yield list(zip(batch["id"].to_pylist(), batch["image"].to_pylist()))


if __name__ == "__main__":
    rows, begun = [], time.time()
    with multiprocessing.Pool(initializer=load) as pool:
        for items in batches():
            rows += pool.map(score, items, chunksize=2)
            if len(rows) % 1280 < 64:
                print(f"{len(rows)} files, {len(rows) / (time.time() - begun):.1f}/s", flush=True)
    table = pd.DataFrame(rows)
    table.to_parquet(OUT / "scores.parquet")
    print(len(table), "files, failed:", table.loc[table["error"] != "", "error"].value_counts().to_dict())
    print("seconds per file, one thread:", table["seconds"].quantile([0.5, 0.9, 0.99]).round(2).to_dict())
