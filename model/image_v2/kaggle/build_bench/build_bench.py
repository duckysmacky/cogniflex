"""Build one part of the image benchmark (CFX_PART: core, wild, social or misc) by streaming public datasets.

Images keep their original bytes. The row schema is described in model/image_v2/views.py.
"""

import collections
import json
import os
import tempfile
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from huggingface_hub import HfApi

from stream import SCALE, SCHEMA, Job, Row, digest, finish, fs, run, summarize, write

OUT = Path(os.environ.get("CFX_OUT", "/kaggle/working"))
PART = os.environ.get("CFX_PART", "misc")
OPENFAKE, SOFAKE = "ComplexDataLab/OpenFake", "saberzl/So-Fake-OOD"
REVISIONS = {
    OPENFAKE: "e1299ba6bb52efd4cec73127aa1d2c3beb63b2e6",  # v2.0
    SOFAKE: "b4b34d16fda2020c2923a21d431d1ab3acbdbaff",
    "OwensLab/CommunityForensics-Eval": "7d4a74a88d2cac93b513c0853bf92c260eaceea0",
    "huggan/wikiart": "d559852d2b232e0fcf195e775866964f0564f2b5",
    "ronantakizawa/webui": "71982976513a2d0faa88930dc57169b0d59b878b",
    "1aurent/unsplash-lite": "3a14e110981b9cdc7e4701fc40d1c2154a5aaaae",
}
# This OpenFake file is reserved for the paired "fresh" slice.
FRESH_DOCCI_FILE = "core/test-00012-of-00013.parquet"
ROBUST_PER_LABEL = {"core": 350, "wild": 300, "social": 350}

def route_core(r: dict, path: str) -> Row | None:
    if r["label"] == "real":
        if r["model"] == "docci" and path == FRESH_DOCCI_FILE:
            return None
        return Row(f"real:{r['model']}", "core", 0, r["model"], id=r["row_id"], caption=r["prompt"] or "")
    if r["type"] == "video":
        return Row(f"video:{r['model']}", "extra", 1, "openfake", r["model"], "video", r["row_id"], r["prompt"] or "")
    return Row(f"ai:{r['model']}", "core", 1, "openfake", r["model"], id=r["row_id"], caption=r["prompt"] or "")


def route_reddit(r: dict, path: str) -> Row | None:
    if r["type"] == "video":
        return Row("video", "extra", 1, "reddit", "reddit-video", "video", r["row_id"]) if r["label"] == "fake" else None
    label = int(r["label"] == "fake")
    return Row(f"image:{label}", "wild", label, "reddit", "reddit" if label else "", id=r["row_id"], caption=r["prompt"] or "")


def route_sofake(r: dict, path: str) -> Row | None:
    if r["scope"] == "REAL":
        return Row(f"real:{r['source_platform']}", "social", 0, r["source_platform"].lower())
    if r["scope"] == "FULL_SYNTHETIC":
        return Row(f"ai:{r['generator']}", "social", 1, "sofake", r["generator"])
    return Row(f"edit:{r['editor']}", "extra", 1, "sofake", r["editor"], "edit")


def route_old(r: dict, path: str) -> Row | None:
    if r["label"] != 1:
        return None
    return Row(f"old:{r['model_name']}", "extra", 1, "commfor-eval", r["model_name"], "old", min_long=256)


JOBS = {
    "core": [
        Job(OPENFAKE, REVISIONS[OPENFAKE], lambda f: f.startswith("core/test-"), ["label", "model", "type", "row_id", "prompt"], route_core,
            lambda k: {"real:docci": 2400, "real:imagenet": 600}.get(k, 60 if k.startswith("video:") else 300)),
    ],
    "wild": [
        Job(OPENFAKE, REVISIONS[OPENFAKE], lambda f: f.startswith("reddit/test-"), ["label", "type", "row_id", "prompt"], route_reddit,
            lambda k: 300 if k == "video" else 2000),
    ],
    "social": [
        Job(SOFAKE, REVISIONS[SOFAKE], lambda f: True, ["scope", "generator", "editor", "source_platform"], route_sofake,
            lambda k: {"real:Reddit": 1200, "real:Tumblr": 500, "real:Bluesky": 300}.get(k, 250 if k[0] == "e" else 150),
            every=3),
    ],
    "misc": [
        Job("OwensLab/CommunityForensics-Eval", REVISIONS["OwensLab/CommunityForensics-Eval"], lambda f: True, ["label", "model_name"], route_old, lambda k: 25,
            image="image_data", every=10, first_group_only=True),
        Job("huggan/wikiart", REVISIONS["huggan/wikiart"], lambda f: True, [], lambda r, p: Row("art", "control", 0, "wikiart"), lambda k: 700,
            every=24),
        Job("ronantakizawa/webui", REVISIONS["ronantakizawa/webui"], lambda f: "/train-" in f, ["viewport"],
            lambda r, p: Row(r["viewport"], "control", 0, "webui-screenshot"), lambda k: 240, every=3),
    ],
}


def unsplash(count: int) -> Iterator[dict]:
    """Photos submitted before 2022, so none of them can be AI-generated."""
    repo, photos = "1aurent/unsplash-lite", []
    for path in HfApi().list_repo_files(repo, repo_type="dataset", revision=REVISIONS[repo]):
        if path.endswith(".parquet"):
            with fs.open(f"datasets/{repo}@{REVISIONS[repo]}/{path}") as handle:
                photos += pq.read_table(handle, columns=["photo"])["photo"].to_pylist()
    date_key = next(k for k in photos[0] if k.startswith("submitted"))
    photos = sorted((p for p in photos if str(p[date_key])[:4] < "2022"), key=lambda p: digest(p["id"]))
    print("unsplash before 2022:", len(photos), flush=True)

    def fetch(photo: dict) -> dict | str:
        try:
            with urllib.request.urlopen(photo["image_url"] + "?w=1600&q=85&fm=jpg", timeout=30) as response:
                return finish(Row("photo", "control", 0, "unsplash", id=f"unsplash-{photo['id']}"), response.read())
        except Exception as error:
            return repr(error)[:80]

    with ThreadPoolExecutor(12) as pool:
        records = list(pool.map(fetch, photos[: round(count * SCALE * 1.05) + 1]))
    print("unsplash failed", collections.Counter(r for r in records if isinstance(r, str)), flush=True)
    yield from [r for r in records if isinstance(r, dict)][: max(1, round(count * SCALE))]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"bench_{PART}.parquet"
    tmp = Path(tempfile.mkdtemp()) / "unflagged.parquet"  # outside OUT, which Kaggle limits to 20 GB

    def records() -> Iterator[dict]:
        for job in JOBS[PART]:
            yield from run(job)
        if PART == "misc":
            yield from unsplash(600)

    index = write(records(), tmp)
    robust = set()
    for name, count in ROBUST_PER_LABEL.items():
        for label in (0, 1):
            ids = sorted((r["id"] for r in index if r["slice"] == name and r["label"] == label), key=digest)
            robust.update(ids[: round(count * SCALE)])

    source = pq.ParquetFile(tmp)
    with pq.ParquetWriter(path, SCHEMA, compression="none") as writer:
        for group in range(source.num_row_groups):
            table = source.read_row_group(group)
            flags = pa.array([i in robust for i in table["id"].to_pylist()])
            writer.write_table(table.set_column(table.schema.get_field_index("robust"), "robust", flags))
    tmp.unlink()

    lines = summarize(index)
    (OUT / f"summary_{PART}.json").write_text(json.dumps({"rows": len(index), "robust": len(robust), "counts": lines}, indent=1))
    print(len(index), "rows", round(path.stat().st_size / 1e9, 2), "GB\n" + "\n".join(lines))


if __name__ == "__main__":
    main()
