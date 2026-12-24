"""Deterministic image views of the benchmark. Every detector and the shortcut audit score the same bytes.

A benchmark row is: id, slice, label (0 real, 1 AI), source, generator, kind, doc_id, caption, sha256,
width, height, format, nbytes, image (original file bytes).

`raw` returns the original bytes. Every other view starts from `norm`, which sends both classes through one
distribution of aspect ratio, size and JPEG quality, so file properties cannot give the label away.
"""

import hashlib
import io
import random

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None

ASPECTS = (1.0, 4 / 3, 3 / 4, 3 / 2, 2 / 3, 16 / 9, 9 / 16)
MIN_LONG, MAX_LONG = 512, 1024
VIEWS = ("raw", "norm", "jpeg75", "jpeg50", "half", "crop", "screenshot", "web")


def load_rgb(data: bytes) -> Image.Image:
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        image = image.convert("RGBA")
        background = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(background, image)
    return image.convert("RGB")


def _jpeg(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, subsampling=2)
    return buffer.getvalue()


def _fit_long(image: Image.Image, long_side: int) -> Image.Image:
    scale = long_side / max(image.size)
    if scale >= 1:
        return image
    return image.resize([max(1, round(side * scale)) for side in image.size], Image.LANCZOS)


def _crop(image: Image.Image, width: int, height: int, x: float = 0.5, y: float = 0.5) -> Image.Image:
    left, top = round((image.width - width) * x), round((image.height - height) * y)
    return image.crop((left, top, left + width, top + height))


def normalize(image: Image.Image, rng: random.Random) -> bytes:
    aspect, long_side, quality = rng.choice(ASPECTS), rng.randint(MIN_LONG, MAX_LONG), rng.randint(70, 95)
    width = min(image.width, round(image.height * aspect))
    height = min(image.height, round(width / aspect))
    return _jpeg(_fit_long(_crop(image, width, height), long_side), quality)


def make_view(data: bytes, row_id: str, view: str) -> bytes:
    if view == "raw":
        return data

    # The normalization draw depends only on the row, so all views of a row share one starting image.
    norm = normalize(load_rgb(data), random.Random(int(hashlib.md5(row_id.encode()).hexdigest(), 16)))
    if view == "norm":
        return norm

    rng = random.Random(int(hashlib.md5(f"{row_id}:{view}".encode()).hexdigest(), 16))
    image = Image.open(io.BytesIO(norm)).convert("RGB")
    if view == "jpeg75":
        return _jpeg(image, 75)
    if view == "jpeg50":
        return _jpeg(image, 50)
    if view == "half":
        return _jpeg(_fit_long(image, max(image.size) // 2), 80)
    if view == "crop":
        side = rng.uniform(0.6, 0.8)
        return _jpeg(_crop(image, round(image.width * side), round(image.height * side), rng.random(), rng.random()), 90)
    if view == "web":
        return _jpeg(Image.open(io.BytesIO(_jpeg(_fit_long(image, 640), 60))), 75)
    if view == "screenshot":
        scale = rng.uniform(0.75, 1.25)
        shot = image.resize([round(side * scale) for side in image.size], Image.BILINEAR)
        margin = round(max(shot.size) * rng.uniform(0, 0.05))
        shot = ImageOps.expand(shot, margin, rng.choice(["white", "#18191c", "#f0f2f5"]))
        buffer = io.BytesIO()
        shot.save(buffer, "PNG")
        return buffer.getvalue()
    raise ValueError(f"Unknown view: {view}")


def _self_check() -> None:
    source = Image.effect_noise((1600, 1200), 60).convert("RGB")
    png, jpeg = io.BytesIO(), io.BytesIO()
    source.save(png, "PNG")
    source.save(jpeg, "JPEG", quality=98)

    for view in VIEWS:
        assert make_view(png.getvalue(), "a", view) == make_view(png.getvalue(), "a", view), view
        load_rgb(make_view(png.getvalue(), "a", view))

    from_png, from_jpeg = (Image.open(io.BytesIO(make_view(b.getvalue(), "a", "norm"))) for b in (png, jpeg))
    assert from_png.size == from_jpeg.size and from_png.quantization == from_jpeg.quantization
    assert MIN_LONG <= max(from_png.size) <= MAX_LONG and not from_png.getexif()


if __name__ == "__main__":
    _self_check()
