# model/AGENTS.md

ML research workspace: data exploration, training, evaluation and export of models. Nothing here is
deployed. Read the root `AGENTS.md` first.

## Setup

```bash
cd model
uv venv --python 3.12
uv pip install -r requirements.txt
```

Select `.venv` as the notebook kernel. Never install into the system Python. New dependencies go to
`requirements.txt` with a lower bound (`package>=X.Y`).

## Layout

- `notebooks/` - training and optimization notebooks (`<topic>_<purpose>.ipynb`)
- `utils/` - research helpers by modality: `image_utils/`, `text_utils/`, `video_utils/`
- `prod_utils/` - code meant to be ported to `inference/`
- `workflow_model/` - model validation script and its workflow definition (not active in CI)
- `artifacts/` - local outputs (checkpoints, metrics, plots); create it yourself, never commit it

New experiments get a clearly named notebook or subpackage, no `test2.py` or `tmp/`. Reusable logic
moves out of notebooks into `utils/`.

## Text detection

Before any work on text detection models, data or benchmarks, read `docs/litmus-text-training.md`:
it has the serving contract, the training recipes, what failed and why, and the next steps.

## Rules

- **Never commit** datasets, weights, checkpoints, `*.npy`, `*.csv` or caches.
- Load data and weights from a configurable path, never a personal one (`/Users/<name>/...`).
- Document every dataset and model in `model/README.md`: source, license if known, local path. If you
  do not know where a file came from, ask the user.
- **Type hints on every function**, in `.py` files and notebooks, in modern syntax.
- Notebooks run top to bottom, keep paths and hyperparameters in one config cell, set random seeds,
  and have heavy outputs cleared before committing.
- Report results with the exact dataset split, metrics and seed.
- Ask before starting training runs or large downloads.
- Production is CPU-only and analyzes pages in real time: report CPU latency and model size when
  proposing a model. Calibrated confidence matters more than a hard label.

## Shipping a model

1. Export the weights, `.safetensors` preferred over `.pth`.
2. Port the minimal typed inference code into `inference/src/cogniflex_inference/detectors/`. Keep
   preprocessing identical to training.
3. Upload the files and an updated model card to the model's `cogniflex/*` Hugging Face repo.
4. Set the new revision in `inference/weights/models.json` and the paths in `inference/config.yaml`.
5. Update the model tables in `model/README.md` and `inference/README.md`.
