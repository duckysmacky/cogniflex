"""Put a calibrated run into a folder that can be uploaded to Hugging Face: `python release.py runs/pe_b224 ship/sepia-image`.

The config also gets the keys that `timm.create_model("hf-hub:...", pretrained=True)` needs.
"""

import json
import os
import sys
from pathlib import Path

KEEP = ["architecture", "image_size", "mean", "std", "logit_scale", "logit_bias", "labels"]


def main() -> None:
    run, release = map(Path, sys.argv[1:])
    release.mkdir(parents=True, exist_ok=True)

    config = {key: value for key, value in json.loads((run / "config.json").read_text()).items() if key in KEEP}
    size = config["image_size"]
    config["num_classes"] = 1
    config["pretrained_cfg"] = {
        "input_size": [3, size, size], "interpolation": "bicubic", "crop_pct": 1.0, "crop_mode": "squash",
        "mean": config["mean"], "std": config["std"], "num_classes": 1, "label_names": ["ai"],
    }
    if config["architecture"].startswith("vit"):
        config["model_args"] = {"img_size": size}
    (release / "config.json").write_text(json.dumps(config, indent=2) + "\n")

    weights = release / "model.safetensors"
    weights.unlink(missing_ok=True)
    os.link(run / "model.safetensors", weights)


if __name__ == "__main__":
    main()
