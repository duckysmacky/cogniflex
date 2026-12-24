"""Detection metrics for the text benchmark.

Scores are P(AI) in [0, 1]. Label 1 = AI, 0 = human.
"""

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score


def tpr_at_fpr(labels: np.ndarray, scores: np.ndarray, max_fpr: float) -> float:
    human = np.sort(scores[labels == 0])
    ai = scores[labels == 1]
    if len(human) == 0 or len(ai) == 0:
        return float("nan")

    threshold = np.quantile(human, 1 - max_fpr, method="higher")
    return float((ai > threshold).mean())


def expected_calibration_error(labels: np.ndarray, scores: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    ids = np.clip(np.digitize(scores, edges[1:-1]), 0, bins - 1)
    total = 0.0

    for b in range(bins):
        mask = ids == b
        if mask.any():
            total += mask.mean() * abs(scores[mask].mean() - labels[mask].mean())

    return float(total)


def summarize(labels: np.ndarray, scores: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    labels = np.asarray(labels).astype(int)
    scores = np.asarray(scores).astype(float)
    predicted = scores >= threshold
    both = 0 < labels.sum() < len(labels)

    return {
        "n": int(len(labels)),
        "auroc": float(roc_auc_score(labels, scores)) if both else float("nan"),
        "tpr@1%fpr": tpr_at_fpr(labels, scores, 0.01),
        "tpr@5%fpr": tpr_at_fpr(labels, scores, 0.05),
        "acc": float((predicted == labels).mean()),
        "fpr": float(predicted[labels == 0].mean()) if (labels == 0).any() else float("nan"),
        "tpr": float(predicted[labels == 1].mean()) if (labels == 1).any() else float("nan"),
        "ece": expected_calibration_error(labels, scores),
        "brier": float(((scores - labels) ** 2).mean()),
    }


def report(frame: pd.DataFrame, score_column: str, slices: list[str], threshold: float = 0.5) -> pd.DataFrame:
    """Overall metrics plus per-slice rows.

    Slices that contain only one class (e.g. one generator) are scored against all human rows,
    so AUROC and TPR@FPR stay meaningful per generator.
    """
    rows = [{"slice": "all", "value": "all", **summarize(frame["label"], frame[score_column], threshold)}]
    human = frame[frame["label"] == 0]

    for column in slices:
        for value, group in frame.groupby(column):
            if group["label"].nunique() == 1 and group["label"].iloc[0] == 1:
                group = pd.concat([group, human])
            rows.append({"slice": column, "value": value, **summarize(group["label"], group[score_column], threshold)})

    return pd.DataFrame(rows)


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    y = np.array([0] * 500 + [1] * 500)
    perfect = y.astype(float)
    assert summarize(y, perfect)["auroc"] == 1.0
    assert summarize(y, perfect)["tpr@1%fpr"] == 1.0
    assert summarize(y, perfect)["ece"] == 0.0

    noisy = np.clip(y * 0.3 + rng.uniform(0, 0.7, len(y)), 0, 1)
    stats = summarize(y, noisy)
    assert 0.5 < stats["auroc"] < 1.0 and 0 <= stats["tpr@1%fpr"] <= 1
    assert summarize(y, np.full(len(y), 0.5))["ece"] == 0.0
    print("metrics self-check ok")
