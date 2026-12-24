"""Extra pre-2022 human text for training, chunked and deduplicated against the benchmark (Kaggle CPU).

Output human2.parquet: text, source, domain, bucket. Chunks sharing any 8-word shingle with a
benchmark text are dropped, so no benchmark document leaks into training.
"""

import hashlib
import random
import re
from collections.abc import Iterator
from pathlib import Path

import pandas as pd
from datasets import load_dataset

OUT = Path("/kaggle/working")
SEED = 13
SOURCES: list[tuple[str, str, dict, str, int]] = [
    # (name, repo, load kwargs, text field, chunks)
    ("fineweb-2019", "HuggingFaceFW/fineweb", {"name": "CC-MAIN-2019-04", "split": "train"}, "text", 9000),
    ("fineweb-2021", "HuggingFaceFW/fineweb", {"name": "CC-MAIN-2021-04", "split": "train"}, "text", 9000),
    ("cnn_dailymail", "abisee/cnn_dailymail", {"name": "3.0.0", "split": "train"}, "article", 8000),
    ("xsum", "EdinburghNLP/xsum", {"split": "train"}, "document", 6000),
    ("pubmed", "ccdv/pubmed-summarization", {"name": "document", "split": "train"}, "abstract", 5000),
    ("arxiv-sum", "ccdv/arxiv-summarization", {"name": "document", "split": "train"}, "abstract", 3000),
    ("pg19", "emozilla/pg19", {"split": "train"}, "text", 3000),
    ("wikipedia", "wikimedia/wikipedia", {"name": "20231101.en", "split": "train"}, "text", 8000),
    ("writingprompts", "euclaise/writingprompts", {"split": "train"}, "story", 3000),
    ("arxiv", "gfissore/arxiv-abstracts-2021", {"split": "train"}, "abstract", 3000),
]


def flat(text: str) -> str:
    return " ".join(str(text).split())


def shingles(words: list[str], n: int = 8) -> set[int]:
    return {hash(" ".join(words[i : i + n]).lower()) for i in range(0, max(0, len(words) - n + 1))}


def chunk(text: str, rng: random.Random) -> str | None:
    sentences = re.split(r"(?<=[.!?])\s+", flat(text))
    if len(sentences) < 2:
        return None
    target = rng.randint(60, 400)
    start = rng.randrange(len(sentences))
    out: list[str] = []
    for sentence in sentences[start:]:
        out.append(sentence)
        if sum(len(s.split()) for s in out) >= target:
            break
    result = " ".join(out)
    return result if len(result.split()) >= 50 else None


def stream(repo: str, kwargs: dict, field: str, skip_every: int) -> Iterator[str]:
    for i, row in enumerate(load_dataset(repo, streaming=True, **kwargs)):
        if i % skip_every == 0 and row.get(field):
            yield row[field]


def main() -> None:
    rng = random.Random(SEED)
    bench = pd.read_parquet(next(Path("/kaggle/input").rglob("bench.parquet")))
    seen: set[int] = set()
    for text in bench["text"]:
        seen |= shingles(flat(text).split())
    print("bench shingles", len(seen), flush=True)

    rows: list[dict] = []
    for name, repo, kwargs, field, n in SOURCES:
        kept = dropped = 0
        # pg19 books are huge: several chunks per book; other sources one chunk per doc, thinned for spread
        per_doc = 6 if name == "pg19" else 1
        for text in stream(repo, kwargs, field, skip_every=1 if name == "pg19" else 3):
            for _ in range(per_doc):
                piece = chunk(text if name != "pg19" else text[rng.randrange(max(1, len(text) - 20000)) :][:20000], rng)
                if piece is None:
                    continue
                if shingles(piece.split()) & seen:
                    dropped += 1
                    continue
                rows.append({"text": piece, "source": name, "domain": name.split("-")[0]})
                kept += 1
            if kept >= n:
                break
        print(name, "kept", kept, "dropped_overlap", dropped, flush=True)

    frame = pd.DataFrame(rows).drop_duplicates("text")
    frame["bucket"] = frame["text"].map(lambda t: int(hashlib.md5(t[:200].encode()).hexdigest()[:8], 16) / 0xFFFFFFFF * 0.85)
    frame.to_parquet(OUT / "human2.parquet", index=False)
    print(frame.groupby("source").size().to_dict())


if __name__ == "__main__":
    main()
