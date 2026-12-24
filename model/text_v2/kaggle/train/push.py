"""Push a training run to Kaggle: `python push.py <run-name> KEY=VALUE ...` (KEY is a CFX_* env var)."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


def main() -> None:
    name, overrides = sys.argv[1], dict(arg.split("=", 1) for arg in sys.argv[2:])
    with tempfile.TemporaryDirectory() as tmp:
        header = "".join(f"import os; os.environ.setdefault({k!r}, {v!r})\n" for k, v in overrides.items())
        (Path(tmp) / "train.py").write_text(header + (HERE / "train.py").read_text())
        metadata = {
            "id": f"duckysmacky/cfx-train-{name}", "title": f"cfx-train-{name}", "code_file": "train.py",
            "language": "python", "kernel_type": "script", "is_private": True, "enable_gpu": True,
            "enable_internet": True, "dataset_sources": ["duckysmacky/cfx-text-bench"] + (["duckysmacky/cfx-fresh-train"] if overrides.pop("FRESH", "1") == "1" else []),
            "competition_sources": [], "kernel_sources": ["duckysmacky/cfx-build-raid", "duckysmacky/cfx-build-pool"] + (["duckysmacky/cfx-build-human2"] if overrides.pop("HUMAN2", "1") == "1" else []),
        }
        (Path(tmp) / "kernel-metadata.json").write_text(json.dumps(metadata))
        subprocess.run(["kaggle", "kernels", "push", "-p", tmp], check=True)


if __name__ == "__main__":
    main()
