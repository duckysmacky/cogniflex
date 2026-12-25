"""Build one part of the image training pool (CFX_PART: ai_frontier, ai_other, real_photo, real_mixed, real_modern_0,
real_modern_1, real_diverse, real_art).

Only permissively licensed sources (CC BY, CC0, CDLA-Permissive, Apache-2.0, MIT) are used. Generators that the
benchmark holds out are skipped. Both classes go through the same step: long side capped at 1152, JPEG quality 95.
"""

import io
import json
import multiprocessing
import os
import re
import signal
import subprocess
import sys
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image

from stream import SCALE, Job, Row, digest, finish, fs, run, summarize, write
from views import load_rgb

OUT = Path(os.environ.get("CFX_OUT", "/kaggle/working"))
PART = os.environ.get("CFX_PART", "real_mixed")
MAX_LONG = 1152
HELD_OUT = re.compile(
    r"gpt-?image-?(1\.5|2)|midjourney-?v?7|nano-?banana-?(pro|2|3)|gemini-3|klein|z-?image|recraft|ernie|ideogram|aurora|"
    r"halfmoon|reve|lumina|frames|illustrious|seedream-?v?5|sora|veo|wan|muse|minimax|krea|mai-image|grok",
    re.IGNORECASE,
)
FRONTIER, PD12M = "Thermostatic/frontier-synthetic-images-2026", "Spawning/PD12M"
PD12M_REVISION = "867988b01138799b89d3ffdd5b4f7e1455951f32"
CLIPART, CLIPART_REVISION = "nyuuzyou/openclipart", "fc4e8a250a3b80d49fab871c6fb4cab34a1dd5ad"
MEGALITH, MEGALITH_REVISION = "Spawning/megalith-cc0", "3aa3a5760d944af63939db9eaf94fdd6c68af888"


def shrink(data: bytes) -> bytes:
    image = load_rgb(data)
    scale = MAX_LONG / max(image.size)
    if scale < 1:
        image = image.resize([round(side * scale) for side in image.size], Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95, subsampling=0)
    return buffer.getvalue()


def route_frontier(r: dict, path: str) -> Row | None:
    name = r["generator"]
    return None if HELD_OUT.search(name) else Row(name, "train", 1, "frontier", name)


def ai(source: str, generator: str, min_long: int = 768) -> Row:
    return Row(source, "train", 1, source, generator, min_long=min_long)


def real(source: str) -> Row:
    return Row(source, "train", 0, source)


JOBS = {
    "ai_frontier": [
        Job(FRONTIER, "cb1df71639329a7e7b21a75bb6e838f3e38434cf", lambda f: True, ["generator"], route_frontier,
            lambda k: 2500, transform=shrink),
    ],
    "ai_other": [
        Job("OwensLab/CommunityForensics", "f0b06f79d20389706bb76c626391fa870e0bf604", lambda f: "/systematic/" in f,
            ["model_name"], lambda r, p: ai("commfor", r["model_name"], 512), lambda k: 8000, image="image_data",
            every=2, head_rows=100, transform=shrink),
        Job("brivangl/midjourney-v6-llava", "fd982f08008591cf739e8a96af2731021a45b4e6", lambda f: True, [],
            lambda r, p: ai("mj6", "midjourney-6"), lambda k: 5000, every=4, head_rows=180, transform=shrink),
        Job("LucasFang/FLUX-Reason-6M", "a92fe58364cbd2273dc10938184f995388052185", lambda f: True, [],
            lambda r, p: ai("flux-reason", "flux.1-dev"), lambda k: 5000, every=40, transform=shrink),
        Job("OpenDatasets/dalle-3-dataset", "96822d5c0b1338ec4bfd04b0d5909fa070e301b6", lambda f: True, [],
            lambda r, p: ai("dalle3", "dall-e-3"), lambda k: 4000, every=3, transform=shrink),
        Job("bitmind/nano-banana", "9ea8da32a5be03f4946e6cb10c2d2f8e90f0a0a4", lambda f: True, [],
            lambda r, p: ai("nano-banana", "nano-banana"), lambda k: 5000, transform=shrink),
    ],
    "real_photo": [
        Job("common-canvas/commoncatalog-cc-by", "80f50fe4a1ca937f37a11be3f8eee5199d776ff3",
            lambda f: re.search(r"least_dim_range=(768|1024|1536|2048|4096)", f) is not None, ["licensename"],
            lambda r, p: real("commoncatalog") if r["licensename"] == "Attribution License" else None,
            lambda k: 28000, image="jpg", every=40, transform=shrink),
    ],
    "real_diverse": [
        Job("KoalaAI/StockImages-CC0", "206f3575579f1187548c6f47042ae9174c0a51fc", lambda f: True, [],
            lambda r, p: real("stock"), lambda k: 4000, transform=shrink),
    ],
    "real_mixed": [
        Job("finedet/openimages", "d492ad4d6c43af64c27bad62a1cdd6a39c6efaa7", lambda f: "/train-" in f, [],
            lambda r, p: real("openimages"), lambda k: 12000, every=20, transform=shrink),
        Job("ronantakizawa/webui", "71982976513a2d0faa88930dc57169b0d59b878b",
            lambda f: re.search(r"/train-000(01|04|07|10)-", f) is not None, ["viewport"],
            lambda r, p: Row(r["viewport"], "train", 0, "webui-screenshot"), lambda k: 1000, transform=shrink),
    ],
}


def pd12m_photos() -> Iterator[dict]:
    """The two photo archives of PD12M that are not Flickr."""
    quota, rows = {"Wikimedia Commons": 12000, "iNaturalist": 3000}, []
    with fs.open(f"datasets/{PD12M}@{PD12M_REVISION}/metadata/pd12m.090.parquet") as handle:
        table = pq.read_table(handle, columns=["id", "url", "source", "width", "height"]).to_pylist()
    for name, count in quota.items():
        chosen = sorted((r for r in table if r["source"] == name and 1024 <= max(r["width"], r["height"]) <= 6000), key=lambda r: digest(r["id"]))
        source = name.split()[0].lower()
        rows += [(Row(source, "train", 0, source, id=r["id"]), r["url"]) for r in chosen[: round(count * SCALE)]]
    return download(rows)


def render_svg(row: dict) -> dict | str:
    import cairosvg

    def give_up(*_: object) -> None:
        raise TimeoutError("slow drawing")

    signal.signal(signal.SIGALRM, give_up)
    signal.alarm(15)
    try:
        svg = row["svg_content"].encode()
        png = cairosvg.svg2png(bytestring=svg, output_width=1024, background_color="white")
        return finish(Row("clipart", "train", 0, "clipart", id=str(digest(row["page_url"]) % 10**12)), png, shrink)
    except Exception as error:
        return repr(error)[:60]
    finally:
        signal.alarm(0)


def clipart(count: int) -> Iterator[dict]:
    """CC0 vector drawings from Openclipart, made before image generators. Short files are icons, very long ones are slow."""
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "cairosvg", "zstandard"], check=True)
    import zstandard

    rows = []
    for index in (0, 6, 12):
        with fs.open(f"datasets/{CLIPART}@{CLIPART_REVISION}/openclipart_{index:02d}.jsonl.zst") as handle:
            for line in io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(handle), "utf-8"):
                r = json.loads(line)
                if r["license"] == "CC0" and r["date_created"][:4] < "2022" and 20_000 < len(r["svg_content"]) < 300_000:
                    rows.append({"page_url": r["page_url"], "svg_content": r["svg_content"]})
    rows = sorted(rows, key=lambda r: digest(r["page_url"]))[: round(count * SCALE)]
    rejected: Counter[str] = Counter()
    with multiprocessing.Pool() as pool:
        for done, record in enumerate(pool.imap(render_svg, rows, chunksize=8), 1):
            if done % 500 == 0:
                print(f"clipart {done}/{len(rows)}", flush=True)
            if isinstance(record, dict):
                yield record
            else:
                rejected[record] += 1
    print("clipart rejected", rejected.most_common(4), flush=True)


def pd12m(per_source: int) -> Iterator[dict]:
    """Public-domain art, scans, illustrations and nature photos, balanced over the museums and archives."""
    by_source: dict[str, list[dict]] = {}
    for index in (3, 40, 77, 114):
        with fs.open(f"datasets/{PD12M}@{PD12M_REVISION}/metadata/pd12m.{index:03d}.parquet") as handle:
            for r in pq.read_table(handle, columns=["id", "url", "source", "width", "height"]).to_pylist():
                if 768 <= max(r["width"], r["height"]) <= 6000:
                    by_source.setdefault(r["source"], []).append(r)
    chosen = [r for rows in by_source.values() for r in sorted(rows, key=lambda r: digest(r["id"]))[: round(per_source * SCALE)]]
    chosen = sorted(chosen, key=lambda r: digest(r["id"]))[: round(12000 * SCALE)]  # keeps the output under 20 GB
    print("pd12m", {k: len(v) for k, v in by_source.items()}, "chosen", len(chosen), flush=True)

    return download([(Row("pd12m", "train", 0, f"pd12m-{r['source'].lower().replace(' ', '-')}", id=r["id"]), r["url"]) for r in chosen])


def megalith(shard: int, per_file: int) -> Iterator[dict]:
    """CC0 Flickr photos taken in 2015-2022: recent cameras and phones, but before generators became common."""
    rows = []
    for index in range(shard, 9, 2):
        with fs.open(f"datasets/{MEGALITH}@{MEGALITH_REVISION}/megalith-cc0.part{index:02d}.parquet") as handle:
            table = pq.read_table(handle, columns=["id", "url", "width", "height"]).to_pylist()
        rows += sorted((r for r in table if max(int(r["width"]), int(r["height"])) >= 1600), key=lambda r: digest(r["id"]))[: round(per_file * SCALE)]
    return download([(Row("megalith", "train", 0, "megalith", id=r["id"]), r["url"]) for r in rows], taken_recently)


def taken_recently(data: bytes) -> bool:
    exif = Image.open(io.BytesIO(data)).getexif()
    date = str(exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132))
    return "2015" <= date[:4] <= "2022"


def download(rows: list[tuple[Row, str]], accept: Callable[[bytes], bool] = lambda data: True) -> Iterator[dict]:
    def fetch(item: tuple[Row, str]) -> dict | str:
        row, url = item
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                data = response.read()
            return finish(row, data, shrink) if accept(data) else "not accepted"
        except Exception as error:
            return repr(error)[:60]

    rejected: Counter[str] = Counter()
    with ThreadPoolExecutor(24) as pool:
        for start in range(0, len(rows), 480):
            for record in pool.map(fetch, rows[start:start + 480]):
                if isinstance(record, dict):
                    yield record
                else:
                    rejected[record] += 1
            print(f"downloaded {start + 480}/{len(rows)}, rejected {rejected.most_common(4)}", flush=True)


def main() -> None:
    def records() -> Iterator[dict]:
        for job in JOBS.get(PART, []):
            yield from run(job)
        if PART == "real_mixed":
            yield from pd12m(1500)
        if PART == "real_art":
            yield from clipart(5000)
        if PART == "real_diverse":
            yield from pd12m_photos()
        if PART.startswith("real_modern"):
            yield from megalith(int(PART[-1]), 4000)

    assert all(HELD_OUT.search(n) for n in ("gpt-image-1.5", "midjourney-7", "nano-banana-pro", "recraft-v3-24-7-25"))
    assert not any(HELD_OUT.search(n) for n in ("dalle-3", "midjourney-5.2", "nano-banana", "imagen-3", "4o-26-3-25"))
    path = OUT / f"train_{PART}.parquet"
    index = write(records(), path)
    lines = summarize(index)
    (OUT / f"summary_{PART}.json").write_text(json.dumps({"rows": len(index), "counts": lines}, indent=1))
    print(len(index), "rows", round(path.stat().st_size / 1e9, 2), "GB\n" + "\n".join(lines[:80]))


if __name__ == "__main__":
    main()
