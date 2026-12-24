"""Generate AI counterparts of human texts through OpenRouter.

Input: JSONL of prompt jobs ({"job_id", "domain", "title", "target_words", "split", ...}).
Output: JSONL appended per finished job, so a run can be resumed.
Spend is tracked from the per-response `usage.cost` and the run stops at --budget.
"""

import argparse
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from prompts import build_prompt

API_URL = "https://openrouter.ai/api/v1/chat/completions"
KEY_URL = "https://openrouter.ai/api/v1/key"

PREAMBLE_RE = re.compile(
    r"^\s*(sure|certainly|of course|here(?:'s| is| are)|absolutely|okay|ok)\b[^\n]*?[:!.]\s*\n+",
    re.IGNORECASE,
)
TRAILER_RE = re.compile(
    r"\n+\s*(?:---+\s*\n+)?\s*(let me know|i hope|feel free|if you(?:'d| would) like|would you like)[^\n]*\s*$",
    re.IGNORECASE,
)


def load_token() -> str:
    token = os.environ.get("OPENROUTER_TOKEN")
    if token:
        return token

    env_path = Path(__file__).resolve().parents[2] / ".env"
    for line in (env_path.read_text().splitlines() if env_path.exists() else []):
        if line.startswith("OPENROUTER_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"')

    raise RuntimeError("OPENROUTER_TOKEN not found")


def key_status(token: str) -> dict:
    request = urllib.request.Request(KEY_URL, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)["data"]


def strip_markdown(text: str) -> str:
    """Pages reach the detector as rendered text, so markdown syntax would be a false AI cue."""
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), text)
    text = re.sub(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.M)
    text = re.sub(r"^(\s*)[-*+]\s+", r"\1", text, flags=re.M)
    return re.sub(r"^\s*(?:---+|\*\*\*+)\s*$\n?", "", text, flags=re.M)


def clean_generation(text: str, title: str) -> str:
    text = strip_markdown(text.strip().strip('"').strip())
    text = PREAMBLE_RE.sub("", text, count=1)
    text = TRAILER_RE.sub("", text)

    lines = text.split("\n")
    first = re.sub(r"[#*_\"]", "", lines[0]).strip().lower().removeprefix("title:").strip()
    if lines and first and title and first == title.strip().lower():
        text = "\n".join(lines[1:])

    return re.sub(r"\n{3,}", "\n\n", text).strip()


def call_model(
    token: str, model: str, prompt: str, temperature: float, max_tokens: int, reasoning: dict | None = None
) -> dict:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning": reasoning or {"enabled": False},
        "usage": {"include": True},
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )

    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(2 ** attempt * 3)
                continue
            raise RuntimeError(f"{model}: HTTP {error.code} {error.read()[:300]!r}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt < 3:
                time.sleep(2 ** attempt * 3)
                continue
            raise RuntimeError(f"{model}: {error}") from error

    raise RuntimeError(f"{model}: retries exhausted")


class Budget:
    def __init__(self, limit: float) -> None:
        self.limit = limit
        self.spent = 0.0
        self.lock = threading.Lock()

    def add(self, cost: float) -> None:
        with self.lock:
            self.spent += cost

    def exhausted(self) -> bool:
        return self.spent >= self.limit


def run_job(job: dict, token: str, budget: Budget, rng: random.Random) -> dict | None:
    if budget.exhausted():
        return None

    prompt, style = build_prompt(job, rng)
    temperature = round(rng.uniform(0.6, 1.1), 2)
    max_tokens = min(1400, int(job["target_words"] * 2.2) + 120)

    reasoning = job.get("reasoning")
    if reasoning:
        max_tokens += int(job.get("reasoning_reserve", 1024))

    reply = call_model(token, job["model"], prompt, temperature, max_tokens, reasoning)
    usage = reply.get("usage", {})
    budget.add(float(usage.get("cost") or 0.0))

    choice = reply["choices"][0]
    raw = choice["message"].get("content") or ""
    text = clean_generation(raw, job.get("title", ""))

    return {
        **job,
        "text": text,
        "raw": raw,
        "prompt": prompt,
        "style": style,
        "temperature": temperature,
        "finish_reason": choice.get("finish_reason"),
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        "cost": usage.get("cost"),
        "served_model": reply.get("model"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--budget", type=float, required=True, help="max USD for this run")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0, help="only run the first N pending jobs")
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()

    token = load_token()
    status = key_status(token)
    print(f"key: limit={status.get('limit')} remaining={status.get('limit_remaining')} usage={status.get('usage')}")

    done = set()
    if args.out.exists():
        done = {json.loads(line)["job_id"] for line in args.out.open() if line.strip()}

    jobs = [json.loads(line) for line in args.jobs.open() if line.strip()]
    pending = [job for job in jobs if job["job_id"] not in done]
    if args.limit:
        pending = pending[: args.limit]
    print(f"jobs: {len(jobs)} total, {len(done)} done, {len(pending)} to run")

    budget = Budget(args.budget)
    write_lock = threading.Lock()
    errors = 0

    def worker(job: dict) -> None:
        nonlocal errors
        rng = random.Random(f"{args.seed}:{job['job_id']}")
        try:
            result = run_job(job, token, budget, rng)
        except Exception as error:
            errors += 1
            print(f"error {job['job_id']}: {error}", flush=True)
            return

        if result is None:
            return

        with write_lock, args.out.open("a") as handle:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(args.workers) as pool:
        for index, _ in enumerate(pool.map(worker, pending), 1):
            if index % 100 == 0:
                print(f"{index}/{len(pending)} spent=${budget.spent:.4f} errors={errors}", flush=True)

    print(f"finished: spent=${budget.spent:.4f} errors={errors} exhausted={budget.exhausted()}")


if __name__ == "__main__":
    main()
