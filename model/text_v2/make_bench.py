"""Assemble the English benchmark parquet from the Kaggle pool outputs and fresh generations.

`group` column:
- core_human / core_ai: bench-split human docs and fresh AI texts written from their titles (headline metric)
- edit: human bench texts lightly edited by an LLM (label 1, reported separately, never in headline)
- raid_old: 2023-era RAID generations of bench-split titles
- control_human, textsight, semeval, rasbt, mage_ood: external corpora never used for training
"""

import argparse
import json
from pathlib import Path

import pandas as pd

SEED = 13
HUMAN_CAP_PER_SOURCE = 1000


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool-dir", type=Path, required=True)
    parser.add_argument("--raid-dir", type=Path, required=True)
    parser.add_argument("--fresh", type=Path, required=True, help="bench generations jsonl")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    pool = pd.read_parquet(args.pool_dir / "pool_human.parquet")
    pool = pool[pool["bucket"] >= 0.85]
    fresh = pd.DataFrame([json.loads(line) for line in args.fresh.open() if line.strip()])
    fresh = fresh[fresh["text"].str.split().str.len() >= 20]

    used_docs = set(fresh["source_doc_id"])
    paired = pool[pool["doc_id"].isin(used_docs)]
    unpaired = pool[~pool["doc_id"].isin(used_docs)].sample(frac=1, random_state=SEED)
    humans = pd.concat([paired, unpaired]).groupby("source").head(HUMAN_CAP_PER_SOURCE)

    parts = [
        pd.DataFrame({"text": humans["text"], "label": 0, "group": "core_human", "source": humans["source"],
                      "domain": humans["domain"], "generator": "human", "doc_id": humans["doc_id"]}),
    ]

    generated = fresh[fresh["kind"] == "generate"]
    parts.append(pd.DataFrame({
        "text": generated["text"], "label": 1, "group": "core_ai", "source": "fresh", "domain": generated["domain"],
        "generator": generated["model"], "heldout_generator": generated["heldout_generator"], "doc_id": generated["source_doc_id"],
        "style": generated["style"],
    }))

    edits = fresh[fresh["kind"] == "edit"]
    parts.append(pd.DataFrame({
        "text": edits["text"], "label": 1, "group": "edit", "source": "fresh", "domain": edits["domain"],
        "generator": edits["model"], "doc_id": edits["source_doc_id"],
    }))

    raid_ai = pd.read_parquet(args.raid_dir / "raid_ai.parquet")
    raid_ai = raid_ai[(raid_ai["bucket"] >= 0.85) & (raid_ai["attack"] == "none")]
    raid_ai = raid_ai.sample(frac=1, random_state=SEED).groupby("model").head(150)
    parts.append(pd.DataFrame({"text": raid_ai["generation"], "label": 1, "group": "raid_old", "source": "raid",
                               "domain": raid_ai["domain"], "generator": raid_ai["model"]}))

    extra = pd.read_parquet(args.pool_dir / "bench_extra.parquet")
    group_of = {"textsight": "textsight", "semeval": "semeval", "rasbt": "rasbt", "20newsgroups": "control_human",
                "asap": "control_human", "mage_ood_gpt": "mage_ood", "mage_ood_gpt_para": "mage_ood"}
    extra["group"] = extra["source"].map(group_of)
    caps = {"rasbt": 1500, "mage_ood": 1000}
    extra = extra.sample(frac=1, random_state=SEED)
    extra = pd.concat([g.head(caps.get(name, len(g))) for name, g in extra.groupby("group")])
    parts.append(extra[["text", "label", "group", "source", "domain", "generator"]])

    bench = pd.concat(parts, ignore_index=True).dropna(subset=["text"])
    bench = bench[bench["text"].str.strip().str.len() > 0].drop_duplicates("text").reset_index(drop=True)
    bench["heldout_generator"] = bench["heldout_generator"].fillna(False).astype(bool)
    bench["words"] = bench["text"].str.split().str.len()
    bench["length_bin"] = pd.cut(bench["words"], [0, 50, 100, 200, 400, 100000], labels=["<50", "50-100", "100-200", "200-400", "400+"]).astype(str)
    bench.insert(0, "row_id", range(len(bench)))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    bench.to_parquet(args.out, index=False)
    print(bench.groupby(["group", "label"]).size())


if __name__ == "__main__":
    main()
