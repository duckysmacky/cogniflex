"""Learned fusion of the static rule score and the model score (COGNIFLEX-46).

Fits a logistic regression on [model logit, static score, rule indicators] over the benchmark core
with 5-fold cross-validation grouped by source document, so every reported number is out-of-fold.
Prints the weights currently in production (`--current`) next to the refit and writes the new weights as JSON.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from metrics import summarize

# backend app.analysis.fusion.text defaults: intercept, model-logit-weight, static-score-weight
PRODUCTION = "-5.46,2.08,1.26"


def logit(p: np.ndarray, eps: float = 1e-4) -> np.ndarray:
    p = np.clip(p, eps, 1 - eps)
    return np.log(p / (1 - p))


def features(frame: pd.DataFrame, rules: list[str], use_rules: bool) -> np.ndarray:
    columns = [logit(frame["p_model"].to_numpy()), frame["aiProbability"].to_numpy()]
    if use_rules:
        fired = frame["rule_ids"].fillna("")
        columns += [fired.str.contains(rule, regex=False).to_numpy(float) for rule in rules]
    return np.column_stack(columns)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bench", type=Path, required=True)
    parser.add_argument("--static", type=Path, required=True)
    parser.add_argument("--scores", type=Path, required=True, help="parquet with row_id + p_ai")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--current", default=PRODUCTION, help="production weights as intercept,logit,static")
    args = parser.parse_args()

    bench = pd.read_parquet(args.bench)
    frame = bench.merge(pd.read_parquet(args.static), on="row_id").merge(
        pd.read_parquet(args.scores).rename(columns={"p_ai": "p_model"}), on="row_id"
    )
    core = frame[frame["group"].isin(["core_human", "core_ai"])].reset_index(drop=True)
    rules = sorted({r for ids in frame["rule_ids"].dropna() for r in ids.split(";") if r})
    labels = core["label"].to_numpy()

    results = {
        "model only": core["p_model"].to_numpy(),
        "static only": core["aiProbability"].to_numpy(),
    }
    intercept, w_logit, w_static = map(float, args.current.split(","))
    current = intercept + w_logit * logit(core["p_model"].to_numpy()) + w_static * core["aiProbability"].to_numpy()
    results["current weights"] = 1 / (1 + np.exp(-current))

    for name, use_rules in (("learned (logit+static)", False), ("learned (+rules)", True)):
        x = features(core, rules, use_rules)
        oof = np.zeros(len(core))
        for train_idx, test_idx in GroupKFold(5).split(x, labels, core["doc_id"].fillna(core["row_id"].astype(str))):
            model = LogisticRegression(max_iter=2000, class_weight="balanced").fit(x[train_idx], labels[train_idx])
            oof[test_idx] = model.predict_proba(x[test_idx])[:, 1]
        results[name] = oof

    table = pd.DataFrame({name: summarize(labels, scores) for name, scores in results.items()}).T
    print(table[["auroc", "tpr@1%fpr", "fpr", "tpr", "ece", "brier"]].round(3).to_string())

    # rule indicators add nothing over the static score with a strong model, so the shipped fit omits them
    final = LogisticRegression(max_iter=2000, class_weight="balanced").fit(features(core, rules, False), labels)
    weights = {"intercept": float(final.intercept_[0]), "model_logit": float(final.coef_[0][0]), "static_score": float(final.coef_[0][1])}
    args.out.write_text(json.dumps(weights, indent=2))
    print(json.dumps(weights, indent=2))


if __name__ == "__main__":
    main()
