#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["huggingface_hub>=1,<2"]
# ///
"""Downloads the models listed in inference/weights/models.json into inference/weights/<name>/."""

import json
from pathlib import Path

from huggingface_hub import snapshot_download

WEIGHTS_DIR = Path(__file__).resolve().parents[1] / "weights"


def main() -> None:
    models = json.loads((WEIGHTS_DIR / "models.json").read_text(encoding="utf-8"))

    for name, model in models.items():
        print(f"[models] {name}: {model['repo']} at {model['revision'][:8]}")
        snapshot_download(
            model["repo"],
            revision=model["revision"],
            local_dir=WEIGHTS_DIR / name,
            ignore_patterns=["README.md", ".gitattributes"],
        )


if __name__ == "__main__":
    main()
