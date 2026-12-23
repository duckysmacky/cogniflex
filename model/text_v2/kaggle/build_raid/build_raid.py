"""Filter RAID train.csv into a human pool and a balanced AI sample (runs on Kaggle CPU)."""

import hashlib
import subprocess
from pathlib import Path

import pandas as pd

OUT = Path("/kaggle/working")
SRC = Path("/tmp/raid_train.csv")
URL = "https://huggingface.co/datasets/liamdugan/raid/resolve/main/train.csv"

ROBUST_ATTACKS = {
    "paraphrase", "synonym", "perplexity_misspelling", "article_deletion",
    "insert_paragraphs", "upper_lower", "whitespace", "number",
}
AI_PER_MODEL_DOMAIN_NONE = 700
AI_PER_MODEL_DOMAIN_ATTACK = 120
SEED = 13


def bucket(key: str) -> float:
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def main() -> None:
    subprocess.run(["wget", "-q", "-O", str(SRC), URL], check=True)
    print("downloaded", SRC.stat().st_size)

    human_parts: list[pd.DataFrame] = []
    ai_parts: list[pd.DataFrame] = []
    columns = ["id", "source_id", "adv_source_id", "model", "decoding", "repetition_penalty", "attack", "domain", "title", "generation"]

    for index, chunk in enumerate(pd.read_csv(SRC, chunksize=250_000, usecols=columns, dtype=str)):
        human = chunk[(chunk["model"] == "human") & (chunk["attack"] == "none")]
        human_parts.append(human)

        ai = chunk[chunk["model"] != "human"]
        ai = ai[(ai["attack"] == "none") | ai["attack"].isin(ROBUST_ATTACKS)]
        # pre-thin to keep memory bounded, final balancing happens below
        ai_parts.append(ai.sample(frac=0.12, random_state=SEED + index))
        print(index, len(chunk), len(human), len(ai), flush=True)

    human = pd.concat(human_parts).drop_duplicates("id")
    ai = pd.concat(ai_parts).drop_duplicates("id")
    SRC.unlink()

    none = ai[ai["attack"] == "none"]
    attacked = ai[ai["attack"] != "none"]
    none = none.sample(frac=1, random_state=SEED).groupby(["model", "domain"]).head(AI_PER_MODEL_DOMAIN_NONE)
    attacked = attacked.sample(frac=1, random_state=SEED).groupby(["model", "domain"]).head(AI_PER_MODEL_DOMAIN_ATTACK)
    ai = pd.concat([none, attacked])

    human["split_key"] = human["id"]
    ai["split_key"] = ai["source_id"]
    for frame in (human, ai):
        frame["bucket"] = frame["split_key"].map(bucket)

    human.to_parquet(OUT / "raid_human.parquet", index=False)
    ai.to_parquet(OUT / "raid_ai.parquet", index=False)

    print("human", len(human), human["domain"].value_counts().to_dict())
    print("ai", len(ai), ai["model"].value_counts().to_dict())
    print("ai attacks", ai["attack"].value_counts().to_dict())


if __name__ == "__main__":
    main()
