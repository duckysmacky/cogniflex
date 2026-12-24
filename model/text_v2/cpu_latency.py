"""CPU latency of an exported detector, loaded the same way the inference service loads it."""

import argparse
import statistics
import sys
import time
from pathlib import Path

import pandas as pd
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "inference/src"))
from cogniflex_inference.detectors.text import TextDetector  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--bench", type=Path, required=True)
    parser.add_argument("--n", type=int, default=40)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()

    torch.set_num_threads(args.threads)
    detector = TextDetector(str(args.model_dir / "model.safetensors"), str(args.model_dir))
    bench = pd.read_parquet(args.bench)
    texts = bench[bench["group"].isin(["core_human", "core_ai"])].sample(args.n, random_state=0)["text"].tolist()

    detector.predict_text(texts[0])
    timings = []
    for text in texts:
        start = time.perf_counter()
        detector.predict_text(text)
        timings.append(time.perf_counter() - start)

    timings.sort()
    size_mb = (args.model_dir / "model.safetensors").stat().st_size / 1e6
    print(f"threads={args.threads} n={len(timings)} p50={statistics.median(timings) * 1000:.0f}ms "
          f"p95={timings[int(len(timings) * 0.95) - 1] * 1000:.0f}ms size={size_mb:.0f}MB")


if __name__ == "__main__":
    main()
