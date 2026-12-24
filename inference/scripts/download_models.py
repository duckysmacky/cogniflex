#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["huggingface_hub>=1,<2"]
# ///
"""Downloads the models listed in inference/weights/models.json into inference/weights/<name>/."""

import argparse
import json
import os
import shutil
from pathlib import Path

from huggingface_hub import snapshot_download

WEIGHTS_DIR = Path(__file__).resolve().parents[1] / "weights"
SOURCE_MARKER = ".source.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Wipe and re-download models even when repo and revision match",
    )
    return parser.parse_args()


def is_current(model_dir: Path, expected: dict[str, str]) -> bool:
    marker = model_dir / SOURCE_MARKER
    if not marker.is_file():
        return False

    try:
        current = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False

    return (
        current.get("repo") == expected["repo"]
        and current.get("revision") == expected["revision"]
    )


def remove_unused_models(active_names: set[str]) -> None:
    for entry in WEIGHTS_DIR.iterdir():
        if entry.is_dir() and entry.name not in active_names:
            print(f"[models] removing unused model: {entry.name}")
            shutil.rmtree(entry)


def main() -> None:
    args = parse_args()
    token = os.getenv("HF_TOKEN") or None
    models = json.loads((WEIGHTS_DIR / "models.json").read_text(encoding="utf-8"))

    remove_unused_models(set(models.keys()))

    for name, model in models.items():
        model_dir = WEIGHTS_DIR / name
        expected = {"repo": model["repo"], "revision": model["revision"]}

        if not args.force and is_current(model_dir, expected):
            print(f"[models] {name}: up to date ({expected['repo']} at {expected['revision'][:8]})")
            continue

        print(f"[models] {name}: {expected['repo']} at {expected['revision'][:8]}")
        # Wipe first so stale files from previous models do not linger or share disk
        if model_dir.exists():
            shutil.rmtree(model_dir)

        snapshot_download(
            expected["repo"],
            revision=expected["revision"],
            local_dir=model_dir,
            token=token,
            ignore_patterns=["README.md", ".gitattributes"],
        )
        (model_dir / SOURCE_MARKER).write_text(
            json.dumps(expected, indent=2) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
