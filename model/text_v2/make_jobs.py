"""Build OpenRouter generation jobs from a human pool.

Human pool parquet columns: doc_id, source, domain, title, text, bucket (uniform [0, 1) split key).
bucket < 0.8 -> train, 0.8-0.85 -> val, >= 0.85 -> bench. Bench jobs reuse bench titles only,
so no prompt or human document is shared between training and the benchmark.
"""

import argparse
import json
import random
from pathlib import Path

import pandas as pd

REASONING_LOW = {"reasoning": {"effort": "low"}, "reasoning_reserve": 800}

TRAIN_GENERATORS: dict[str, dict] = {
    "deepseek/deepseek-v4-flash": {},
    "google/gemma-4-31b-it": {},
    "openai/gpt-6-luna": {},
    "qwen/qwen3.8-flash": {},
    "mistralai/mistral-small-2603": {},
    "anthropic/claude-haiku-5.5": {},
    "google/gemini-3.1-flash-lite": {},
    "z-ai/glm-5.3-flash": REASONING_LOW,
    "minimax/minimax-m3.1-flash": REASONING_LOW,
}

# Never used for training: measures generalization to unseen vendors and bigger models.
HELDOUT_GENERATORS: dict[str, tuple[int, dict]] = {
    "x-ai/grok-4.3": (150, {}),
    "moonshotai/kimi-k2.6": (150, {}),
    "openai/gpt-5.4-mini": (120, {}),
    "anthropic/claude-sonnet-5": (40, {}),
}


def split_of(bucket: float) -> str:
    return "train" if bucket < 0.8 else "val" if bucket < 0.85 else "bench"


def target_words(text: str) -> int:
    return max(80, min(400, len(text.split())))


def make_job(row: pd.Series, model: str, extra: dict, split: str, kind: str = "generate") -> dict:
    return {
        "job_id": f"{kind}:{split}:{model}:{row.doc_id}",
        "kind": kind,
        "model": model,
        "domain": row.domain,
        "title": row.title,
        "target_words": target_words(row.text),
        "split": split,
        "source_doc_id": row.doc_id,
        "source": row.source,
        "heldout_generator": model in HELDOUT_GENERATORS,
        **extra,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--train-per-generator", type=int, default=400)
    parser.add_argument("--bench-per-train-generator", type=int, default=55)
    parser.add_argument("--edit-jobs", type=int, default=150)
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    pool = pd.read_parquet(args.pool)
    pool = pool[pool["title"].fillna("").str.len().between(5, 200)].copy()
    pool["split"] = pool["bucket"].map(split_of)
    print(pool.groupby(["split", "domain"]).size().unstack(0))

    def stratified(frame: pd.DataFrame, n: int) -> pd.DataFrame:
        frame = frame.sample(frac=1, random_state=rng.randrange(10**9))
        per_domain = max(1, n // frame["domain"].nunique())
        return frame.groupby("domain").head(per_domain).head(n)

    train_rows = pool[pool["split"] == "train"]
    bench_rows = pool[pool["split"] == "bench"]
    train_jobs: list[dict] = []
    bench_jobs: list[dict] = []

    # Each human title is used by at most one generator, so topic cannot identify the generator.
    used: set[str] = set()

    def take(frame: pd.DataFrame, n: int) -> pd.DataFrame:
        picked = stratified(frame[~frame["doc_id"].isin(used)], n)
        used.update(picked["doc_id"])
        return picked

    for model, extra in TRAIN_GENERATORS.items():
        train_jobs += [make_job(r, model, extra, "train") for r in take(train_rows, args.train_per_generator).itertuples()]
        bench_jobs += [make_job(r, model, extra, "bench") for r in take(bench_rows, args.bench_per_train_generator).itertuples()]

    for model, (n, extra) in HELDOUT_GENERATORS.items():
        bench_jobs += [make_job(r, model, extra, "bench") for r in take(bench_rows, n).itertuples()]

    edit_models = list(TRAIN_GENERATORS)[:4] + ["x-ai/grok-4.3"]
    edit_rows = take(bench_rows[bench_rows["text"].str.split().str.len().between(60, 400)], args.edit_jobs)
    for i, row in enumerate(edit_rows.itertuples()):
        model = edit_models[i % len(edit_models)]
        job = make_job(row, model, TRAIN_GENERATORS.get(model, {}), "bench", kind="edit")
        job["human_text"] = row.text
        bench_jobs.append(job)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, jobs in (("bench_jobs.jsonl", bench_jobs), ("train_jobs.jsonl", train_jobs)):
        rng.shuffle(jobs)
        with (args.out_dir / name).open("w") as handle:
            for job in jobs:
                handle.write(json.dumps(job, ensure_ascii=False) + "\n")
        print(name, len(jobs))


if __name__ == "__main__":
    main()
