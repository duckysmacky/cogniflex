"""Assemble human pools and extra labelled corpora for training and the benchmark (Kaggle CPU).

Outputs (all with a uniform `bucket` split key: <0.8 train, 0.8-0.85 val, >=0.85 bench):
- pool_human.parquet: titled human docs used both as the human class and as prompts for fresh AI text
- train_extra.parquet: MAGE train sample + rasbt train (label 1 = AI)
- bench_extra.parquet: corpora used only in the benchmark (label 1 = AI)
"""

import hashlib
from pathlib import Path

import pandas as pd
from datasets import load_dataset
from huggingface_hub import hf_hub_download

OUT = Path("/kaggle/working")
RAID = next(Path("/kaggle/input").rglob("raid_human.parquet")).parent
SEED = 13


def bucket(key: str) -> float:
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def words(text: str) -> int:
    return len(str(text).split())


def keep_prose(frame: pd.DataFrame, low: int = 40, high: int = 1500) -> pd.DataFrame:
    frame = frame[frame["text"].map(words).between(low, high)]
    return frame.drop_duplicates("text")


def raid_humans() -> pd.DataFrame:
    frame = pd.read_parquet(RAID / "raid_human.parquet")
    return pd.DataFrame({
        "doc_id": "raid:" + frame["id"], "source": "raid", "domain": frame["domain"],
        "title": frame["title"], "text": frame["generation"],
    })


def aeslc() -> pd.DataFrame:
    parts = [load_dataset("Yale-LILY/aeslc", split=s).to_pandas() for s in ("train", "validation", "test")]
    frame = pd.concat(parts, ignore_index=True)
    return pd.DataFrame({
        "doc_id": "aeslc:" + frame.index.astype(str), "source": "aeslc", "domain": "email",
        "title": frame["subject_line"], "text": frame["email_body"],
    })


def eli5(n: int = 6000) -> pd.DataFrame:
    stream = load_dataset("sentence-transformers/eli5", "pair", split="train", streaming=True)
    rows = []
    for i, row in enumerate(stream):
        if words(row["answer"]) >= 60:
            rows.append({"doc_id": f"eli5:{i}", "source": "eli5", "domain": "qa", "title": row["question"], "text": row["answer"]})
        if len(rows) >= n:
            break
    return pd.DataFrame(rows)


def amazon(n: int = 6000) -> pd.DataFrame:
    stream = load_dataset("fancyzhx/amazon_polarity", split="test", streaming=True)
    rows = []
    for i, row in enumerate(stream):
        if words(row["content"]) >= 60:
            rows.append({"doc_id": f"amazon:{i}", "source": "amazon", "domain": "product_review", "title": row["title"], "text": row["content"]})
        if len(rows) >= n:
            break
    return pd.DataFrame(rows)


def mage() -> tuple[pd.DataFrame, pd.DataFrame]:
    def read(name: str) -> pd.DataFrame:
        frame = pd.read_csv(hf_hub_download("yaful/MAGE", name, repo_type="dataset"))
        return pd.DataFrame({"text": frame["text"], "label": 1 - frame["label"].astype(int), "src": frame["src"]})

    train = keep_prose(read("train.csv"))
    train = train.sample(frac=1, random_state=SEED).groupby("label").head(30000)
    train = train.assign(source="mage", domain=train["src"].str.split("_").str[0], generator=train["src"])

    ood = pd.concat([read("test_ood_set_gpt.csv").assign(source="mage_ood_gpt"), read("test_ood_set_gpt_para.csv").assign(source="mage_ood_gpt_para")])
    ood = ood.assign(domain="mixed", generator=ood["src"])
    return train, ood


def rasbt() -> tuple[pd.DataFrame, pd.DataFrame]:
    def split(name: str) -> pd.DataFrame:
        frame = load_dataset("rasbt/human-vs-ai-50k", split=name).to_pandas()
        frame = frame[frame["generator_model"].fillna("").str.contains("repair") == False]
        return pd.DataFrame({
            "text": frame["text"], "label": frame["label"].astype(int), "source": "rasbt",
            "domain": frame["source_collection"].fillna("rasbt"), "generator": frame["generator_model"].fillna("human"),
            "group": frame["group_id"].astype(str),
        })

    train = split("train")
    # Kimi stays unseen in training so the benchmark can measure an unseen vendor.
    train = train[~train["generator"].str.contains("kimi", case=False)]
    return train, split("test")


def textsight() -> pd.DataFrame:
    parts = []
    for config in ("ai_generated_2026", "human_wikipedia_pre2022", "human_pmc_ccby_nonanglophone", "human_literature_publicdomain"):
        frame = load_dataset("textsightai/ai-text-detection-benchmark-2026", config, split="train").to_pandas()
        parts.append(pd.DataFrame({
            "text": frame["text"], "label": int(config.startswith("ai")), "source": "textsight", "domain": config,
            "generator": frame["source"].astype(str) if config.startswith("ai") else "human",
        }))
    return pd.concat(parts, ignore_index=True)


def semeval(n_per_model: int = 150) -> pd.DataFrame:
    frame = load_dataset("d0rj/SemEval2024-task8", "subtaskA_monolingual", split="test").to_pandas()
    frame = frame.sample(frac=1, random_state=SEED).groupby("model").head(n_per_model)
    return pd.DataFrame({"text": frame["text"], "label": frame["label"].astype(int), "source": "semeval", "domain": frame["source"], "generator": frame["model"]})


def human_controls() -> pd.DataFrame:
    news = load_dataset("SetFit/20_newsgroups", split="test").to_pandas().sample(frac=1, random_state=SEED)
    essays = load_dataset("llm-aes/asap-7-original", split="train").to_pandas().sample(frac=1, random_state=SEED)
    essay_col = "essay" if "essay" in essays else "text"
    parts = [
        pd.DataFrame({"text": news["text"], "source": "20newsgroups", "domain": "usenet"}),
        pd.DataFrame({"text": essays[essay_col], "source": "asap", "domain": "student_essay"}),
    ]
    frame = keep_prose(pd.concat(parts, ignore_index=True), low=40).groupby("source").head(400)
    return frame.assign(label=0, generator="human")


def main() -> None:
    pool = pd.concat([raid_humans(), aeslc(), eli5(), amazon()], ignore_index=True)
    pool = keep_prose(pool.dropna(subset=["text", "title"]))
    pool["bucket"] = pool["doc_id"].map(bucket)
    pool.to_parquet(OUT / "pool_human.parquet", index=False)
    print("pool", pool.groupby(["source", "domain"]).size().to_dict())

    mage_train, mage_ood = mage()
    rasbt_train, rasbt_test = rasbt()
    train_extra = pd.concat([mage_train, rasbt_train], ignore_index=True)
    train_extra["bucket"] = train_extra["text"].map(lambda t: bucket(t[:200]))
    rasbt_mask = train_extra["source"] == "rasbt"
    train_extra.loc[rasbt_mask, "bucket"] = train_extra.loc[rasbt_mask, "group"].map(bucket)
    train_extra.to_parquet(OUT / "train_extra.parquet", index=False)
    print("train_extra", train_extra.groupby(["source", "label"]).size().to_dict())

    bench_extra = pd.concat([textsight(), semeval(), human_controls(), rasbt_test, mage_ood], ignore_index=True)
    bench_extra = bench_extra.dropna(subset=["text"])
    bench_extra.to_parquet(OUT / "bench_extra.parquet", index=False)
    print("bench_extra", bench_extra.groupby(["source", "label"]).size().to_dict())


if __name__ == "__main__":
    main()
