"""Compare detectors on the image benchmark.

`python evaluate.py --meta meta.parquet --scores a.parquet [b.parquet ...] [--view norm] [--out report.csv]`

Score files have `id`, `view` and one `p_<detector>` column per detector. `headline` is core + wild + social + fresh.
Flag rates marked `@2%` use the threshold that gives the detector 2% FPR on headline real images of the same view.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "text_v2"))
from metrics import summarize  # noqa: E402

HEADLINE = ("core", "wild", "social", "fresh")


def load_scores(paths: list[Path]) -> pd.DataFrame:
    """Combine files with different detectors and files with different rows of the same detector."""
    frames = [pd.read_parquet(path) for path in paths]
    scores = pd.concat([f[["id", "view"] + [c for c in f if c.startswith("p_")]] for f in frames]).groupby(["id", "view"])
    if (scores.count() > 1).any(axis=None):
        raise ValueError("Two score files have the same detector, image and view")
    return scores.first().reset_index()


def slice_rows(frame: pd.DataFrame, column: str, faces: pd.Series | None) -> list[dict]:
    headline = frame[frame["slice"].isin(HEADLINE)]
    groups = {"headline": headline} | {name: frame[frame["slice"] == name] for name in HEADLINE}
    if faces is not None:
        has_face = headline["id"].map(faces).fillna(0) > 0.01
        groups |= {"faces": headline[has_face], "no faces": headline[~has_face]}

    rows = [{"group": name, **summarize(g["label"], g[column])} for name, g in groups.items() if g["label"].nunique() == 2]
    real = headline.loc[headline["label"] == 0, column]
    threshold = float(np.quantile(real, 0.98, method="higher"))
    flagged = frame.assign(flag=frame[column] > threshold)

    for (name, source), g in flagged[flagged["label"] == 0].groupby(["slice", "source"]):
        rows.append({"group": f"real {name}/{source}", "n": len(g), "flag@2%": g["flag"].mean(), "fpr": (g[column] >= 0.5).mean()})
    ai = flagged[flagged["label"] == 1]
    for (name, kind, generator), g in ai.groupby(["slice", "kind", "generator"]):
        if len(g) >= 15:
            rows.append({"group": f"ai {name}/{kind}/{generator}", "n": len(g), "flag@2%": g["flag"].mean(), "tpr": (g[column] >= 0.5).mean()})
    for (name, kind), g in ai[ai["slice"] == "extra"].groupby(["slice", "kind"]):
        rows.append({"group": f"ai {name}/{kind} (all)", "n": len(g), "flag@2%": g["flag"].mean(), "tpr": (g[column] >= 0.5).mean()})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--meta", type=Path, required=True)
    parser.add_argument("--scores", type=Path, nargs="+", required=True)
    parser.add_argument("--view", default="norm")
    parser.add_argument("--common", metavar="DETECTOR", help="keep only the rows this detector scored")
    parser.add_argument("--full", action="store_true", help="print every source and generator")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    meta, scores = pd.read_parquet(args.meta), load_scores(args.scores)
    faces = None
    for path in args.scores:
        frame = pd.read_parquet(path)
        if "face_yunet" in frame:
            faces = frame[frame["view"] == "norm"].set_index("id")["face_yunet"]

    if args.common:
        scores = scores[scores[f"p_{args.common}"].notna()]
    detectors, report = [c for c in scores if c.startswith("p_")], []
    for view in scores["view"].unique():
        frame = meta.merge(scores[scores["view"] == view], on="id")
        for column in detectors:
            valid = frame[frame[column].notna()]
            if valid.empty:
                continue
            report += [{"detector": column[2:], "view": view, "missing": len(frame) - len(valid), **r}
                       for r in slice_rows(valid, column, faces)]

    # Robustness compares the same rows in every view.
    robust = meta.loc[meta["robust"], ["id", "label"]].merge(scores, on="id")
    robustness = pd.DataFrame([
        {"detector": c[2:], "view": view, **summarize(g["label"], g[c])}
        for c in detectors for view, g in robust[robust[c].notna()].groupby("view") if g["label"].nunique() == 2
    ])

    table = pd.DataFrame(report)
    if args.out:
        table.to_csv(args.out, index=False)
    pd.set_option("display.width", 220, "display.max_rows", 500, "display.max_colwidth", 60)
    main_columns = ["detector", "group", "n", "auroc", "tpr@1%fpr", "tpr@5%fpr", "fpr", "tpr", "ece"]
    chosen = table[table["view"] == args.view]
    print(chosen[chosen["auroc"].notna()][main_columns].round(3).to_string(index=False))
    if args.full:
        detail = chosen[chosen["auroc"].isna()].pivot_table(index=["group", "n"], columns="detector", values="flag@2%")
        print(detail.round(3).to_string())
    if len(robustness):
        print(robustness.pivot_table(index="view", columns="detector", values=["auroc", "tpr@5%fpr"]).round(3).to_string())


if __name__ == "__main__":
    main()
