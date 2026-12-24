"""Push a script kernel: `python push.py <script.py> <kernel-slug> [gpu] [KEY=VALUE ...] [with:<module.py> | dataset:<ref> | kernel:<ref> ...]`.

Modules given with `with:` are embedded verbatim, because a script kernel is a single file.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

OWNER = "duckysmacky"


def main() -> None:
    script, slug, *rest = sys.argv[1:]
    env = dict(a.split("=", 1) for a in rest if "=" in a and ":" not in a.split("=")[0])
    refs = {kind: [a.split(":", 1)[1] for a in rest if a.startswith(kind + ":")] for kind in ("with", "dataset", "kernel")}
    header = "".join(f"import os; os.environ.setdefault({k!r}, {v!r})\n" for k, v in env.items())

    for module in map(Path, refs["with"]):
        header += f"open({module.name!r}, 'w').write({module.read_text()!r})\n"
    if refs["with"]:
        header += "import sys; sys.path.insert(0, '.')\n"

    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "main.py").write_text(header + Path(script).read_text())
        (Path(tmp) / "kernel-metadata.json").write_text(json.dumps({
            "id": f"{OWNER}/{slug}", "title": slug, "code_file": "main.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": "gpu" in rest, "enable_internet": True,
            "dataset_sources": refs["dataset"], "kernel_sources": refs["kernel"], "competition_sources": [],
        }))
        accelerator = ["--accelerator", "NvidiaTeslaT4"] if "gpu" in rest else []
        subprocess.run(["kaggle", "kernels", "push", "-p", tmp, *accelerator], check=True)


if __name__ == "__main__":
    main()
