"""Build the paired fresh benchmark. Run with python -I and the uv dependencies below.

uv run --no-project --python 3.12 --with huggingface_hub --with pyarrow --with pillow --with requests python -I fresh.py
"""

import argparse
import base64
import fcntl
import hashlib
import io
import json
import os
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
from itertools import islice
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit

import pyarrow.parquet as pq
import requests
from huggingface_hub import HfFileSystem
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent / "kaggle"))
import stream

ROOT = Path(os.environ.get("CFX_FRESH", "~/cfx-work/img/fresh")).expanduser()
REAL = ROOT / "real"
AI = ROOT / "ai"
LOG = ROOT / "generations.jsonl"
API = "https://openrouter.ai/api/v1"
CAP = Decimal("2.45")
MODELS = "black-forest-labs/flux-3-image-klein bytedance-seed/seedream-5-5 tencent/hy-image-v3.5-preview meta/muse-image-2 recraft/recraft-v4.1-flash minimax/minimax-h3-image qwen/qwen-image-2.1-turbo krea/krea-2-medium-turbo microsoft/mai-image-2.7-flash google/gemini-nano-banana-3 x-ai/grok-imagine-image-2.0".split()
RATIOS = ("1:1", "3:2", "2:3", "16:9", "9:16", "4:3")
PEOPLE = re.compile(r"\b(man|men|woman|women|person|people|boy|girl|child|children|baby|couple|crowd|"
                    r"pedestrians?|workers?|players?|riders?|bride|groom|family|friends|portrait|"
                    r"hands?|fingers?|faces?|human|portrait|tourists?|students?|athletes?)\b", re.I)
TOPICS = {
    "street": "street road city building car urban architecture alley",
    "interior": "room kitchen interior bedroom living furniture sofa office",
    "food": "food coffee meal dish fruit cake pizza salad bread drink",
    "animal": "dog cat animal bird horse wildlife fish deer",
    "product": "watch phone laptop camera shoes bottle product headphones",
    "landscape": "mountain forest lake sea beach landscape valley sunset",
}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open()] if path.exists() else []


def append(path: Path, row: dict) -> None:
    with path.open("a") as out:
        out.write(json.dumps(row) + "\n")
        out.flush()
        os.fsync(out.fileno())


def inspect(data: bytes, real: bool = False) -> dict:
    if real and len(data) >= 10_000_000:
        raise ValueError("too large")
    with Image.open(io.BytesIO(data)) as image:
        if real and max(image.size) < 1024:
            raise ValueError("too small")
        if image.width * image.height > 40_000_000:
            raise ValueError("too many pixels")
        image.load()
        return dict(width=image.width, height=image.height, format=image.format,
                    nbytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def save(path: Path, data: bytes) -> None:
    temp = path.with_suffix(".part")
    temp.write_bytes(data)
    temp.replace(path)


def drop(source: str, source_id: str, reason: str) -> None:
    append(ROOT / f"{source}-drops.jsonl", dict(source_id=source_id, reason=reason))


def collect(source: str, job: dict, data: bytes) -> bool:
    try:
        info = inspect(data, True)
    except Exception as error:
        drop(source, job["source_id"], str(error)[:100])
        return False

    doc = source + "-" + digest(job["source_id"])[:24]
    save(REAL / doc, data)
    append(ROOT / f"{source}.jsonl", dict(job, doc_id=doc, source=source, **info))
    return True


def docci() -> None:
    source = "docci"
    old = read(ROOT / "docci.jsonl")
    seen = {row["source_id"] for row in old}
    path = "datasets/ComplexDataLab/OpenFake@v2.0/core/test-00012-of-00013.parquet"
    with HfFileSystem().open(path, block_size=1024**2) as remote:
        file = pq.ParquetFile(remote, pre_buffer=False)
        for group in range(file.num_row_groups):
            if len(seen) >= 250:
                break
            meta = file.read_row_group(group, columns=["row_id", "model", "prompt"]).to_pylist()
            selected = [(i, row) for i, row in enumerate(meta)
                        if row["model"] == source and row["row_id"] not in seen]
            if not selected:
                continue
            images = file.read_row_group(group, columns=["image.bytes"], use_threads=False).column(0)
            for i, row in selected:
                caption = (row["prompt"] or "").strip()
                if not caption:
                    drop(source, row["row_id"], "missing prompt")
                    continue
                job = dict(source_id=row["row_id"], caption=caption, people=bool(PEOPLE.search(caption)))
                if collect(source, job, images[i].as_py()["bytes"]):
                    seen.add(row["row_id"])
                    if len(seen) == 250:
                        break
            del images
            print("docci", group, len(seen), flush=True)


def candidates() -> Iterator[dict]:
    fs = HfFileSystem()
    path = "datasets/1aurent/unsplash-lite/data/train-00000-of-00003.parquet"
    with fs.open(path, block_size=1024**2) as remote:
        file = pq.ParquetFile(remote, pre_buffer=False)
        for group in range(file.num_row_groups):
            cols = ["photo.id", "photo.image_url", "photo.description", "photo.submitted_at", "ai.description"]
            for row in file.read_row_group(group, columns=cols).to_pylist():
                photo = row["photo"]
                date = photo["submitted_at"]
                if not date or not re.match(r"^\d{4}-", date) or date >= "2022":
                    continue
                field = "photo"
                caption = (photo["description"] or "").strip()
                if caption.lower() in ("", "nan"):
                    field = "ai"
                    caption = (row["ai"]["description"] or "").strip()
                url = photo["image_url"]
                if not caption or caption.lower() == "nan" or urlsplit(url).netloc != "images.unsplash.com":
                    continue
                people = bool(PEOPLE.search(caption))
                words = set(re.findall(r"\w+", caption.lower()))
                topic = next((name for name, keys in TOPICS.items() if words.intersection(keys.split())), "other")
                yield dict(source_id=photo["id"], caption=caption, field=field, submitted_at=date,
                           people=people, topic="people" if people else topic, url=url)


def download(job: dict) -> bytes | str:
    try:
        with requests.get(job["url"], params={"w": 1600}, timeout=30, stream=True,
                          allow_redirects=False) as response:
            if response.status_code != 200:
                return f"HTTP {response.status_code}"
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) >= 10_000_000:
                    return "too large"
            return bytes(data)
    except requests.RequestException as error:
        return type(error).__name__


def unsplash() -> None:
    old = read(ROOT / "unsplash.jsonl")
    docci_rows = read(ROOT / "docci.jsonl")
    if len(docci_rows) != 250:
        raise RuntimeError("finish docci first")
    target = 200 - sum(row["people"] for row in docci_rows)
    if sum(row["people"] for row in old) > target:
        excess = [row for row in old if row["people"]][target:]
        if read(LOG):
            raise RuntimeError("finish sampling before generation")
        old = [row for row in old if row not in excess]
        save(ROOT / "unsplash.jsonl", "".join(json.dumps(row) + "\n" for row in old).encode())
        for row in excess:
            drop("unsplash", row["source_id"], "people quota")
            (REAL / row["doc_id"]).unlink()
    seen = {row["source_id"] for row in old}
    counts = Counter(row["topic"] for row in old)
    print("unsplash people target", target, flush=True)
    pools = defaultdict(list)
    for job in candidates():
        if job["source_id"] not in seen and len(pools[job["topic"]]) < 300:
            pools[job["topic"]].append(job)
        if min(len(pools[t]) for t in (*TOPICS, "people")) >= 180:
            break

    with ThreadPoolExecutor(8) as pool:
        while len(seen) < 250:
            batch = []
            planned = counts.copy()
            for _ in range(min(8, 250 - len(seen))):
                topics = [t for t in TOPICS if pools[t]]
                topic = "people" if planned["people"] < target else min(topics, key=planned.__getitem__, default="other")
                if not pools[topic]:
                    raise RuntimeError("exhausted candidates")
                job = pools[topic].pop()
                if job["source_id"] in seen:
                    continue
                batch.append(job)
                planned[topic] += 1
            for job, result in zip(batch, pool.map(download, batch)):
                if isinstance(result, str):
                    drop("unsplash", job["source_id"], result)
                elif collect("unsplash", job, result):
                    seen.add(job["source_id"])
                    counts[job["topic"]] += 1
            print("unsplash", len(seen), counts, flush=True)


def prompt(job: dict) -> dict:
    key = digest(job["doc_id"])
    styles = ("amateur phone photo", "candid snapshot", "press photo", "product photo")
    prefix = styles[int(key[2:4], 16) % 4] + ": " if int(key[:2], 16) < 154 else ""
    return dict(doc_id=job["doc_id"], prompt=prefix + job["caption"],
                aspect_ratio=RATIOS[int(key[4:8], 16) % len(RATIOS)])


def jobs() -> list[dict]:
    rows = read(ROOT / "docci.jsonl") + read(ROOT / "unsplash.jsonl")
    return sorted(rows, key=lambda row: digest("order:" + row["doc_id"]))


def codex_jobs() -> None:
    used = {row["doc_id"] for row in read(LOG)}
    for row in jobs()[-150:][::-1]:
        if row["doc_id"] not in used:
            print(json.dumps(prompt(row)))


def load_token() -> str:
    return os.environ["OPENROUTER_TOKEN"]


def key_status() -> dict:
    response = requests.get(API + "/key", headers={"Authorization": "Bearer " + load_token()}, timeout=30)
    response.raise_for_status()
    return response.json()["data"]


def generate(job: dict) -> dict:
    model = job["generator"]
    body = dict(model=model, prompt=job["prompt"], aspect_ratio=job["aspect_ratio"], n=1)
    if model not in (MODELS[4], MODELS[8]):
        body["resolution"] = "1K"
    if model == MODELS[-1]:
        body["quality"] = "low"
    result = dict(job, cost=None, paired_real=False)
    try:
        response = requests.post(API + "/images", json=body, timeout=160,
                                 headers={"Authorization": "Bearer " + load_token()})
        reply = response.json()
        result["cost"] = reply.get("usage", {}).get("cost")
        result["request_id"] = reply.get("id")
        if not response.ok or "error" in reply:
            result["error"] = f"HTTP {response.status_code}"
            if response.status_code in (400, 402, 403, 404, 422, 429):
                result["cost"] = result["cost"] or 0
            if response.status_code == 403 and "limit exceeded" in str(reply.get("error", "")).lower():
                result["error"] = "HTTP 403 key limit"
            return result
        data = base64.b64decode(reply["data"][0]["b64_json"], validate=True)
        info = inspect(data)
        save(AI / job["doc_id"], data)
        return dict(result, paired_real=True, **info)
    except Exception as error:
        return dict(result, error=type(error).__name__)


def spent() -> Decimal:
    baseline = ROOT / "baseline.json"
    status = key_status()
    if not baseline.exists():
        if read(LOG):
            raise RuntimeError("missing baseline")
        save(baseline, json.dumps({"usage": status["usage"]}).encode())
    delta = Decimal(str(status["usage"])) - Decimal(str(json.loads(baseline.read_text())["usage"]))
    rows = read(LOG)
    total = sum(Decimal(str(row["cost"])) for row in rows if row["cost"] is not None)
    print("key delta", delta, "logged", total, "remaining", status["limit_remaining"], flush=True)
    if any(row["cost"] is None for row in rows):
        raise RuntimeError("unknown cost, reconcile with key before continuing")
    return max(total, delta, CAP - Decimal(str(status["limit_remaining"])))


def run_batch(batch: list[dict]) -> None:
    pending = ROOT / "pending.json"
    if pending.exists():
        raise RuntimeError("unresolved requests")
    save(pending, json.dumps(batch).encode())
    with ThreadPoolExecutor(1) as pool:  # OpenRouter reserves far more than the price per open request
        futures = [pool.submit(generate, job) for job in batch]
        for future in as_completed(futures):
            result = future.result()
            append(LOG, result)
            print(result["generator"], result["cost"], result.get("error", result.get("format")), flush=True)
    pending.unlink()


def probe() -> None:
    if len(jobs()) != 500:
        raise RuntimeError("finish sampling before generation")
    rows = read(LOG)
    done = {r["generator"] for r in rows if r.get("probe")}
    used = {r["doc_id"] for r in rows}
    photos = iter(row for row in jobs() if row["doc_id"] not in used)
    batch = [dict(prompt(next(photos)), generator=model, probe=True) for model in MODELS if model not in done]
    if batch:
        if spent() + Decimal("0.12") * len(batch) > CAP:
            raise RuntimeError("probe budget")
        run_batch(batch)
    prices = {r["generator"]: r["cost"] for r in read(LOG) if r.get("probe")}
    save(ROOT / "prices.json", json.dumps(prices, indent=2).encode())
    spent()


def produce() -> None:
    """Fill every model to 15 pairs, cheapest first, while the budget lasts."""
    prices = json.loads((ROOT / "prices.json").read_text())

    while True:
        rows = read(LOG)
        used = {row["doc_id"] for row in rows}
        photos = iter([row for row in jobs()[:-150] if row["doc_id"] not in used])
        paired = Counter(row["generator"] for row in rows if row["paired_real"])
        failed = Counter(row["generator"] for row in rows if not row["paired_real"])
        remaining = CAP - spent()
        batch = []
        # A failed probe has no usable price, so its model is skipped.
        for model in sorted(filter(prices.get, MODELS), key=prices.get):
            reserve = Decimal(str(prices[model])) * Decimal("1.2")
            need = 0 if failed[model] >= 7 else 15 - paired[model]
            for photo in islice(photos, max(0, min(need, 8 - len(batch), int(remaining / reserve)))):
                batch.append(dict(prompt(photo), generator=model))
                remaining -= reserve
        if not batch:
            break
        run_batch(batch)
        if any(r.get("error") in ("HTTP 402", "HTTP 403 key limit") for r in read(LOG)[-len(batch):]):
            break


def codex(pairs: list[list[str]]) -> None:
    photos = {row["doc_id"]: row for row in jobs()}
    done = {r["doc_id"] for r in read(LOG)}
    for doc, path in pairs:
        if doc in done:
            continue
        result = dict(prompt(photos[doc]), generator="codex-imagegen", cost=0, paired_real=False)
        if path:
            data = Path(path).read_bytes()
            info = inspect(data)
            save(AI / doc, data)
            result.update(info, paired_real=True)
        else:
            result["error"] = "imagegen failed"
        append(LOG, result)
        done.add(doc)


def export() -> None:
    photos = {row["doc_id"]: row for row in jobs()}
    results = read(LOG)
    paired = {row["doc_id"]: row for row in results if row["paired_real"]}
    assert len({row["doc_id"] for row in results}) == len(results)
    assert len(photos) == 500 and set(photos) >= {row["doc_id"] for row in results}
    missing = [{"doc_id": doc, "reason": "unassigned"} for doc in photos if doc not in paired]
    errors = {row["doc_id"]: row["error"] for row in results if not row["paired_real"]}
    for row in missing:
        row["reason"] = errors.get(row["doc_id"], row["reason"])
    save(ROOT / "unpaired.jsonl", "".join(json.dumps(row) + "\n" for row in missing).encode())

    def records() -> Iterator[dict]:
        for doc, ai in paired.items():
            real = photos[doc]
            for label, row in enumerate((real, ai)):
                data = ((AI if label else REAL) / doc).read_bytes()
                info = inspect(data, not label)
                assert all(row[k] == v for k, v in info.items())
                source = ("codex" if ai["generator"] == "codex-imagegen" else "openrouter") if label else real["source"]
                yield dict(id=f"fresh-{'ai' if label else 'real'}-{doc}", slice="fresh", label=label, source=source,
                           generator=ai["generator"] if label else "", kind="image", doc_id=doc, caption=real["caption"],
                           dhash=stream.dhash(Image.open(io.BytesIO(data))), private=stream.digest(doc) % 5 == 0,
                           robust=False, image=data, **info)

    temp = ROOT / "fresh.part"
    stream.write(records(), temp)
    verify(temp, paired)
    temp.replace(ROOT / "bench_fresh.parquet")


def verify(path: Path, paired: dict) -> None:
    seen = set()
    counts = Counter()
    sizes = defaultdict(list)
    for batch in pq.ParquetFile(path).iter_batches(batch_size=8, use_threads=False):
        for row in batch.to_pylist():
            doc = row["doc_id"]
            assert doc in paired and row["id"] not in seen
            seen.add(row["id"])
            counts[doc, row["label"]] += 1
            info = inspect(row["image"], not row["label"])
            assert all(row[k] == v for k, v in info.items())
            sizes[row["generator"] or row["source"]].append(info)
    assert len(seen) == 2 * len(paired)
    assert all(counts[doc, label] == 1 for doc in paired for label in (0, 1))
    for model, images in sizes.items():
        lengths = sorted(i["nbytes"] for i in images)
        print(model, len(images), Counter(i["format"] for i in images),
              "median bytes", lengths[len(lengths) // 2],
              "sizes", sorted({(i["width"], i["height"]) for i in images}))


def self_check() -> None:
    items = [prompt(dict(doc_id=str(i), caption="a tree")) for i in range(1000)]
    assert items[0] == prompt(dict(doc_id="0", caption="a tree"))
    assert 550 < sum(i["prompt"] != "a tree" for i in items) < 650
    assert {i["aspect_ratio"] for i in items} == set(RATIOS)
    assert len({i["doc_id"] for i in items}) == 1000


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["docci", "unsplash", "probe", "produce", "codex_jobs", "codex", "export", "check"])
    parser.add_argument("pairs", nargs="*")
    args = parser.parse_args()
    self_check()
    if args.action == "check":
        return
    for folder in (REAL, AI):
        folder.mkdir(parents=True, exist_ok=True)
    lock_name = "openrouter" if args.action in ("probe", "produce") else args.action
    with (ROOT / f"{lock_name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "codex":
            codex([pair.split("=", 1) for pair in args.pairs])
        else:
            globals()[args.action]()


if __name__ == "__main__":
    main()
