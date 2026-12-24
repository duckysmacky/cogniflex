"""Benchmark report: merge detector score files with bench.parquet and print metric tables.

Score files are parquet with `row_id` and one P(AI) column per detector.
Headline = core_human vs core_ai (fresh generations of bench titles). Single-class groups
(edit, raid_old, control_human) are scored against core_human / core_ai respectively.
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from metrics import summarize

KEYS = ["auroc", "tpr@1%fpr", "tpr@5%fpr", "fpr", "tpr", "ece"]


def evaluate(bench: pd.DataFrame, column: str) -> pd.DataFrame:
    scored = bench.dropna(subset=[column])
    core = scored[scored["group"].isin(["core_human", "core_ai"])]
    human = core[core["label"] == 0]
    ai = core[core["label"] == 1]
    rows: list[dict] = []

    def add(name: str, frame: pd.DataFrame) -> None:
        if len(frame) and frame["label"].nunique() == 2:
            rows.append({"slice": name, **summarize(frame["label"].to_numpy(), frame[column].to_numpy())})

    add("core", core)
    add("core seen generators", pd.concat([human, ai[~ai["heldout_generator"]]]))
    add("core held-out generators", pd.concat([human, ai[ai["heldout_generator"]]]))
    for generator, group in ai.groupby("generator"):
        add(f"gen {generator}", pd.concat([human, group]))
    for domain, group in core.groupby("domain"):
        add(f"domain {domain}", group)
    for length, group in core.groupby("length_bin"):
        add(f"len {length}", group)
    for style, group in ai.fillna({"style": ""}).groupby("style"):
        add(f"style '{style[:30]}'", pd.concat([human, group]))

    add("edit (vs core human)", pd.concat([human, scored[scored["group"] == "edit"]]))
    add("raid_old (vs core human)", pd.concat([human, scored[scored["group"] == "raid_old"]]))
    add("control_human (vs core ai)", pd.concat([ai, scored[scored["group"] == "control_human"]]))
    for group in ("rasbt", "semeval", "mage_ood", "textsight"):
        add(group, scored[scored["group"] == group])

    return pd.DataFrame(rows).set_index("slice")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bench", type=Path, required=True)
    parser.add_argument("--scores", type=Path, nargs="+", required=True)
    parser.add_argument("--detectors", nargs="*", default=None, help="only these columns")
    parser.add_argument("--full", action="store_true", help="print every slice per detector")
    parser.add_argument("--out", type=Path, default=None, help="write all results to csv")
    args = parser.parse_args()

    bench = pd.read_parquet(args.bench)
    for path in args.scores:
        scores = pd.read_parquet(path)
        bench = bench.merge(scores, on="row_id", how="left", suffixes=("", f"_{path.stem}"))

    columns = args.detectors or [c for c in bench.columns if c not in pd.read_parquet(args.bench).columns and np.issubdtype(bench[c].dtype, np.number)]
    results = {column: evaluate(bench, column) for column in columns}

    summary = pd.DataFrame({
        column: {
            "core auroc": r.loc["core", "auroc"],
            "core tpr@1%fpr": r.loc["core", "tpr@1%fpr"],
            "core fpr@0.5": r.loc["core", "fpr"],
            "core tpr@0.5": r.loc["core", "tpr"],
            "core ece": r.loc["core", "ece"],
            "held-out auroc": r.loc["core held-out generators", "auroc"],
            "held-out tpr@1%fpr": r.loc["core held-out generators", "tpr@1%fpr"],
            "edit tpr@0.5": r.loc["edit (vs core human)", "tpr"],
            "control fpr@0.5": r.loc["control_human (vs core ai)", "fpr"],
            "rasbt auroc": r.loc["rasbt", "auroc"] if "rasbt" in r.index else np.nan,
            "semeval auroc": r.loc["semeval", "auroc"] if "semeval" in r.index else np.nan,
            "mage_ood auroc": r.loc["mage_ood", "auroc"] if "mage_ood" in r.index else np.nan,
        }
        for column, r in results.items()
    }).T

    pd.set_option("display.width", 220, "display.max_columns", 30, "display.max_rows", 200)
    print(summary.round(3).to_string())

    if args.full:
        for column, r in results.items():
            print(f"\n## {column}\n{r[['n'] + KEYS].round(3).to_string()}")

    if args.out:
        pd.concat(results, names=["detector"]).to_csv(args.out)


if __name__ == "__main__":
    main()
