"""Calibrate a trained image detector on the public part of the benchmark and check it on the private part.

The scale and bias come from a logistic regression on the model's logit, with both classes weighted equally.
--target-fpr lowers the bias so that a score of 0.5 flags that share of the public real images. With --write, both
go into the run's config.json.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

HEADLINE = ["core", "wild", "social", "fresh"]
MAX_LOGIT = 12  # float32 probabilities are too coarse to recover larger logits


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p.astype(np.float64), 1e-7, 1 - 1e-7)
    return np.log(p / (1 - p))


def sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-x))


def ece(labels: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    """Class-balanced expected calibration error."""
    weights = np.where(labels == 1, 0.5 / (labels == 1).sum(), 0.5 / (labels == 0).sum())
    which = np.minimum((p * bins).astype(int), bins - 1)
    return sum(abs((weights * (labels - p))[which == b].sum()) for b in range(bins))


def report(name: str, rows: pd.DataFrame, p: np.ndarray) -> None:
    y = rows["label"].to_numpy()
    line = f"{name:22s} auroc {roc_auc_score(y, p):.3f}  fpr {(p[y == 0] >= 0.5).mean():.3f}  tpr {(p[y == 1] >= 0.5).mean():.3f}"
    print(f"{line}  fpr@0.9 {(p[y == 0] >= 0.9).mean():.3f}  tpr@0.9 {(p[y == 1] >= 0.9).mean():.3f}  ece {ece(y, p):.3f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meta", type=Path, required=True, help="benchmark metadata parquet")
    parser.add_argument("--run", type=Path, required=True, help="folder with config.json and bench_scores.parquet")
    parser.add_argument("--target-fpr", type=float, default=1.0)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    config_path = args.run / "config.json"
    config = json.loads(config_path.read_text())
    scores = pd.read_parquet(args.run / "bench_scores.parquet").query("view == 'norm'")
    column = next(c for c in scores.columns if c.startswith("p_"))
    rows = pd.read_parquet(args.meta).merge(scores[["id", column]], on="id")
    rows = rows[rows["slice"].isin(HEADLINE)].reset_index(drop=True)

    exported = logit(rows[column].to_numpy())
    if np.abs(exported).max() > MAX_LOGIT:
        raise SystemExit("Some scores are saturated, so their logits are lost. Export logits before calibrating this run.")
    public = ~rows["private"].to_numpy()
    fit = LogisticRegression(class_weight="balanced").fit(exported[public, None], rows["label"][public])
    scale, bias = float(fit.coef_[0, 0]), float(fit.intercept_[0])

    real = exported[public & (rows["label"] == 0).to_numpy()]
    strict_bias = min(bias, -scale * float(np.quantile(real, 1 - args.target_fpr)))
    print(f"scale {scale:.3f}  bias {bias:.3f} -> {strict_bias:.3f} (AI share {sigmoid(np.array(strict_bias - bias)):.2f})")

    private = rows[~public]
    before = exported[~public]
    report("private, exported", private, sigmoid(before))
    report("private, calibrated", private, sigmoid(scale * before + bias))
    report("private, strict", private, sigmoid(scale * before + strict_bias))
    for name, group in private.groupby("slice"):
        report(f"  strict, {name}", group, sigmoid(scale * exported[group.index] + strict_bias))

    if args.write:
        backup = config.setdefault("trained_calibration", [config["logit_scale"], config["logit_bias"]])
        if [config["logit_scale"], config["logit_bias"]] != backup:
            raise SystemExit("config.json is already calibrated")
        config["logit_scale"], config["logit_bias"] = backup[0] * scale, backup[1] * scale + strict_bias
        config_path.write_text(json.dumps(config, indent=2) + "\n")


if __name__ == "__main__":
    main()
