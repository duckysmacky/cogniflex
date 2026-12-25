"""Shortcut audit: can file properties alone separate real from AI images, on the raw files and after `norm`?

Also writes meta.parquet (the benchmark without image bytes) for local evaluation, and views.parquet (`norm` for
every row, the robustness views for `robust` rows) so that training runs do not render views on GPU time.
"""

import io
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold, cross_val_predict

from views import VIEWS, make_view

BENCH = Path(os.environ.get("CFX_BENCH_DIR", "/kaggle/input"))
OUT = Path(os.environ.get("CFX_OUT", "/kaggle/working"))
SHAPE = ["width", "height", "long", "aspect", "megapixels"]
CONTAINER = ["format", "exif", "qtable", "progressive", "subsampling"]
FEATURE_SETS = {"container": CONTAINER, "shape": SHAPE, "container+shape": CONTAINER + SHAPE,
                "bytes_per_pixel": ["bpp"], "all": CONTAINER + SHAPE + ["bpp"]}


def features(data: bytes) -> dict[str, float]:
    image = Image.open(io.BytesIO(data))
    width, height = image.size
    tables = getattr(image, "quantization", None) or {}
    return {
        "width": width, "height": height, "long": max(width, height), "aspect": width / height,
        "megapixels": width * height / 1e6, "format": ["JPEG", "PNG", "WEBP"].index(image.format) if image.format in ("JPEG", "PNG", "WEBP") else 3,
        "exif": float(bool(image.getexif())), "qtable": float(sum(tables[0])) if tables else -1.0,
        "progressive": float("progressive" in image.info), "bpp": len(data) / (width * height),
        "subsampling": float(image.layer[0][1]) if image.format == "JPEG" and getattr(image, "layer", None) else -1.0,
    }


def work(item: tuple[str, bytes, bool]) -> tuple[list[dict], list[dict]]:
    row_id, data, robust = item
    rows, rendered = [], []
    for view in VIEWS if robust else VIEWS[:2]:
        try:
            image = make_view(data, row_id, view)
            if view in VIEWS[:2]:
                rows.append({"id": row_id, "view": view, **features(image)})
            if view != "raw":
                rendered.append({"id": row_id, "view": view, "image": image})
        except Exception as error:
            rows.append({"id": row_id, "view": view, "error": repr(error)[:100]})
    return rows, rendered


def separability(frame: pd.DataFrame, columns: list[str]) -> float:
    if frame["label"].nunique() < 2:
        return float("nan")
    model = HistGradientBoostingClassifier(max_iter=150, random_state=13)
    scores = cross_val_predict(model, frame[columns], frame["label"], groups=frame["doc_id"], cv=GroupKFold(5),
                               method="predict_proba")[:, 1]
    return round(float(roc_auc_score(frame["label"], scores)), 3)


def main() -> None:
    files = sorted(p for p in BENCH.rglob("*.parquet") if pq.read_schema(p).names[-1] == "image")
    print([str(p) for p in files], flush=True)
    meta, rows = [], []
    schema = pa.schema([("id", pa.string()), ("view", pa.string()), ("image", pa.binary())])
    with ProcessPoolExecutor(os.cpu_count()) as pool, pq.ParquetWriter(OUT / "views.parquet", schema, compression="none") as writer:
        for path in files:
            parquet = pq.ParquetFile(path)
            meta.append(parquet.read(columns=[c for c in parquet.schema_arrow.names if c != "image"]).to_pandas())
            for batch in parquet.iter_batches(batch_size=128, columns=["id", "image", "robust"]):
                items = list(zip(*(batch[c].to_pylist() for c in ("id", "image", "robust"))))
                for done, rendered in pool.map(work, items, chunksize=8):
                    rows += done
                    writer.write_table(pa.Table.from_pylist(rendered, schema)) if rendered else None
            print(path.name, len(rows), flush=True)

    bench = pd.concat(meta, ignore_index=True)
    assert bench["id"].is_unique
    bench.to_parquet(OUT / "meta.parquet")
    table = pd.DataFrame(rows).merge(bench[["id", "slice", "label", "doc_id", "source"]], on="id")
    table.to_parquet(OUT / "file_features.parquet")
    if "error" in table:
        print("failed views", table["error"].notna().sum())
        table = table[table["error"].isna()]

    results = {}
    groups = {name: table[table["slice"] == name] for name in ("core", "wild", "social", "fresh")}
    groups["headline"] = table[table["slice"].isin(groups)]
    for name, group in groups.items():
        for view in ("raw", "norm"):
            part = group[group["view"] == view].reset_index(drop=True)
            if len(part):
                results[f"{name}/{view}"] = {"n": len(part)} | {k: separability(part, v) for k, v in FEATURE_SETS.items()}
                print(name, view, results[f"{name}/{view}"], flush=True)
    (OUT / "audit.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    np.random.seed(13)
    main()
