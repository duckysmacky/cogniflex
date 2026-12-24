"""Stream public parquet datasets into benchmark or training rows with per-key quotas.

Row groups are visited in a seeded random order and rows are accepted until the quota of their key is full.
"""

import collections
import hashlib
import io
import os
import random
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from huggingface_hub import HfApi, HfFileSystem
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
SCALE = float(os.environ.get("CFX_SCALE", "1"))
SEED = 13
MAX_BYTES = 10 * 1024 * 1024  # the backend rejects larger images

SCHEMA = pa.schema([
    ("id", pa.string()), ("slice", pa.string()), ("label", pa.int8()), ("source", pa.string()),
    ("generator", pa.string()), ("kind", pa.string()), ("doc_id", pa.string()), ("caption", pa.string()),
    ("sha256", pa.string()), ("dhash", pa.string()), ("width", pa.int32()), ("height", pa.int32()),
    ("format", pa.string()), ("nbytes", pa.int32()), ("private", pa.bool_()), ("robust", pa.bool_()),
    ("image", pa.binary()),
])

fs = HfFileSystem()


@dataclass
class Row:
    """A candidate row: `key` selects the quota it counts against."""

    key: str
    slice: str
    label: int
    source: str
    generator: str = ""
    kind: str = "image"
    id: str = ""
    caption: str = ""
    min_long: int = 768


@dataclass
class Job:
    repo: str
    revision: str
    files: Callable[[str], bool]
    meta: list[str]
    route: Callable[[dict, str], Row | None]
    quota: Callable[[str], int]
    image: str = "image"
    every: int = 1
    first_group_only: bool = False
    head_rows: int = 0  # for files with one huge row group: stream only the first rows
    transform: Callable[[bytes], bytes] | None = None
    counts: collections.Counter = field(default_factory=collections.Counter)
    rejected: collections.Counter = field(default_factory=collections.Counter)

    def open_quota(self, key: str) -> bool:
        return self.counts[key] < max(1, round(self.quota(key) * SCALE))


def digest(text: str) -> int:
    return int(hashlib.md5(text.encode()).hexdigest(), 16)


def dhash(image: Image.Image) -> str:
    pixels = list(image.convert("L").resize((9, 8), Image.BILINEAR).getdata())
    bits = [pixels[r * 9 + c] > pixels[r * 9 + c + 1] for r in range(8) for c in range(8)]
    return f"{int(''.join('01'[b] for b in bits), 2):016x}"


def finish(row: Row, data: bytes, transform: Callable[[bytes], bytes] | None = None) -> dict | str:
    """Return the output record, or the reason the image was rejected."""
    if len(data) > MAX_BYTES:
        return "too_large"
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception:
        return "undecodable"
    if max(image.size) < row.min_long or min(image.size) < 256:
        return "too_small"

    sha = hashlib.sha256(data).hexdigest()
    if transform:
        data = transform(data)
        image = Image.open(io.BytesIO(data))
    row_id = f"{row.slice}-{row.id or sha[:16]}"
    return {
        "id": row_id, "slice": row.slice, "label": row.label, "source": row.source, "generator": row.generator,
        "kind": row.kind, "doc_id": row_id, "caption": row.caption[:2000], "sha256": sha, "dhash": dhash(image),
        "width": image.width, "height": image.height, "format": image.format, "nbytes": len(data),
        "private": digest(row_id) % 5 == 0, "robust": False, "image": data,
    }


def read_meta(job: Job, path: str) -> list[tuple[str, int, list[Row | None]]]:
    with fs.open(f"datasets/{job.repo}@{job.revision}/{path}", block_size=2**18) as handle:
        parquet = pq.ParquetFile(handle)
        if job.head_rows:
            batch = next(parquet.iter_batches(batch_size=job.head_rows, columns=job.meta)).to_pylist() if job.meta else [{}] * job.head_rows
            return [(path, 0, [job.route(r, path) for r in batch])]
        groups = [0] if job.first_group_only else range(parquet.metadata.num_row_groups)
        if not job.meta:
            return [(path, g, [job.route({}, path)] * parquet.metadata.row_group(g).num_rows) for g in groups]
        return [(path, g, [job.route(r, path) for r in parquet.read_row_group(g, columns=job.meta).to_pylist()])
                for g in groups]


def read_images(job: Job, path: str, group: int, rows: list[Row | None]) -> list[tuple[Row, dict | str]]:
    wanted = [(i, row) for i, row in enumerate(rows) if row and job.open_quota(row.key)]
    if not wanted:
        return []
    for attempt in range(4):
        try:
            with fs.open(f"datasets/{job.repo}@{job.revision}/{path}", block_size=2**23) as handle:
                # Without a buffer size pyarrow loads the whole column chunk, several GB in single-group files.
                parquet = pq.ParquetFile(handle, buffer_size=2**23 if job.head_rows else 0)
                if job.head_rows:
                    column = next(parquet.iter_batches(batch_size=job.head_rows, columns=[job.image])).column(job.image)
                else:
                    column = parquet.read_row_group(group, columns=[job.image])[job.image]
                break
        except Exception as error:
            print("retry", path, group, repr(error)[:120], flush=True)
    else:
        return [(row, "download_failed") for _, row in wanted]

    result = []
    for i, row in wanted:
        value = column[i].as_py()
        data = value["bytes"] if isinstance(value, dict) else value
        result.append((row, finish(row, data, job.transform) if data else "empty"))
    return result


def run(job: Job) -> Iterator[dict]:
    files = [f for f in sorted(HfApi().list_repo_files(job.repo, repo_type="dataset", revision=job.revision))
             if f.endswith(".parquet") and job.files(f)][:: job.every]
    with ThreadPoolExecutor(8) as pool:
        groups = [g for part in pool.map(lambda f: read_meta(job, f), files) for g in part]
    available = collections.Counter(row.key for _, _, rows in groups for row in rows if row)
    print(job.repo, "files", len(files), "groups", len(groups), "available", dict(available.most_common(60)), flush=True)

    random.Random(SEED).shuffle(groups)
    with ThreadPoolExecutor(6) as pool:
        for start in range(0, len(groups), 12):
            open_keys = [k for k in available if job.open_quota(k)]
            if not open_keys:
                break
            for batch in pool.map(lambda g: read_images(job, *g), groups[start:start + 12]):
                for row, record in batch:
                    if isinstance(record, str):
                        job.rejected[f"{row.key}:{record}"] += 1
                    elif job.open_quota(row.key):
                        job.counts[row.key] += 1
                        yield record
            if start % 120 == 0:
                print(start, "/", len(groups), sum(job.counts.values()), flush=True)
    print("accepted", dict(job.counts), "\nrejected", dict(job.rejected.most_common(40)), flush=True)


def write(records: Iterable[dict], path: Path) -> list[dict]:
    """Write unique records and return them without their images."""
    seen, index, buffer = set(), [], []
    with pq.ParquetWriter(path, SCHEMA, compression="none") as writer:
        for record in records:
            if record["sha256"] in seen:
                continue
            seen.add(record["sha256"])
            index.append({k: v for k, v in record.items() if k not in ("image", "caption")})
            buffer.append(record)
            if len(buffer) == 64:
                writer.write_table(pa.Table.from_pylist(buffer, SCHEMA))
                buffer.clear()
        if buffer:
            writer.write_table(pa.Table.from_pylist(buffer, SCHEMA))
    assert len({r["id"] for r in index}) == len(index), "duplicate ids"
    return index


def summarize(index: list[dict]) -> list[str]:
    counts = collections.Counter((r["slice"], r["label"], r["kind"], r["source"], r["generator"]) for r in index)
    return ["/".join(map(str, k)) + f" = {v}" for k, v in sorted(counts.items())]
