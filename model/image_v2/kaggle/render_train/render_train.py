"""Render one part of the training pool on CPU: random web processing is too slow to run on GPU time.

Every training image gets VARIANTS renditions, every validation image its `norm` view. The encoded bytes go one after
another into <part>.bin, and <part>.index.parquet says where each one is.
"""

import io
import math
import multiprocessing
import os
import random
import time
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
from PIL import Image, ImageFilter

from views import ASPECTS, _crop, _fit_long, _jpeg, make_view

INPUT = Path(os.environ.get("CFX_INPUT", "/kaggle/input"))
OUT = Path(os.environ.get("CFX_OUT", "/kaggle/working"))
VARIANTS = int(os.environ.get("CFX_VARIANTS", "3"))
COLUMNS = ["id", "label", "source", "generator", "dhash"]


def is_validation(row_id: str) -> bool:
    return random.Random(row_id).random() < 0.04


def augment(image: Image.Image, rng: random.Random) -> bytes:
    """The same random web processing for both classes: crop, resize, blur, one or two re-encodes."""
    if rng.random() < 0.7:
        aspect = rng.choice(ASPECTS)
        width = min(image.width, round(image.height * aspect))
        height = min(image.height, round(width / aspect))
        area = rng.uniform(0.7, 1.0)
        image = _crop(image, round(width * area), round(height * area), rng.random(), rng.random())
    if rng.random() < 0.8:
        image = _fit_long(image, round(math.exp(rng.uniform(math.log(256), math.log(1152)))))
    if rng.random() < 0.1:
        scale = rng.uniform(0.75, 1.3)
        image = image.resize([max(32, round(s * scale)) for s in image.size], Image.BILINEAR)
    if rng.random() < 0.1:
        image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 1.2)))

    if rng.random() < 0.15:
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=97, subsampling=0)
        return buffer.getvalue()
    if rng.random() < 0.33:
        image = Image.open(io.BytesIO(_jpeg(image, rng.randint(40, 95)))).convert("RGB")
    if rng.random() < 0.2:
        buffer = io.BytesIO()
        image.save(buffer, "WEBP", quality=rng.randint(50, 95), method=0)
        return buffer.getvalue()
    return _jpeg(image, rng.randint(40, 95))


def render(item: tuple[str, bytes]) -> list[bytes]:
    row_id, data = item
    if is_validation(row_id):
        return [make_view(data, row_id, "norm")]
    image = Image.open(io.BytesIO(data)).convert("RGB")
    return [augment(image, random.Random(f"{row_id}/{v}")) for v in range(VARIANTS)]


def main() -> None:
    started = time.time()
    for path in sorted(INPUT.rglob("train_*.parquet")):
        name, rows, offset, done = path.stem, [], 0, 0
        with multiprocessing.Pool() as pool, (OUT / f"{name}.bin").open("wb") as blob:
            for batch in pq.ParquetFile(path).iter_batches(256, columns=COLUMNS + ["image"]):
                records = batch.select(COLUMNS).to_pylist()
                items = zip((r["id"] for r in records), batch["image"].to_pylist())
                for record, variants in zip(records, pool.map(render, items, chunksize=8)):
                    for variant, data in enumerate(variants):
                        blob.write(data)
                        rows.append(record | {"variant": variant, "validation": is_validation(record["id"]),
                                              "file": f"{name}.bin", "offset": offset, "size": len(data)})
                        offset += len(data)
                done += len(records)
                if done % 2560 == 0:
                    print(f"{name} {done} images, {offset / 1e9:.1f} GB, {done / (time.time() - started):.0f} images/s", flush=True)
        pd.DataFrame(rows).to_parquet(OUT / f"{name}.index.parquet")
        print(f"{name}: {done} images, {len(rows)} files, {offset / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
