# inference/AGENTS.md

Python gRPC service that serves the ML models to the backend. Read the root `AGENTS.md` first.

## Stack

- Python **3.12** (`.python-version`), managed by **uv** (`pyproject.toml` + `uv.lock`, `uv_build` backend)
- **just** as the task runner (`justfile`)
- `grpcio` / `grpcio-tools`, `protobuf`; stubs generated from `../proto` into `generated/` (gitignored)
- PyTorch + torchvision from the **CPU-only** index (`pytorch-cpu` in `pyproject.toml`), Hugging Face
  `transformers` (RoBERTa text model), ResNet18 image models, OpenCV headless, Pillow, safetensors, PyYAML
- Docker image: `ghcr.io/astral-sh/uv:python3.12-bookworm-slim` (see `Dockerfile`); models are
  not part of the image, `docker-compose.yml` mounts `weights/`

## Build and run

```bash
cd inference
just sync                       # uv sync -> .venv
just download-models            # fetch model files into weights/
just proto                      # generate gRPC stubs (the server also does this if stale)
just run                        # gRPC server on $GRPC_HOST:$GRPC_PORT (default [::]:50051)
just test-text "some text"      # manual client against a running server
just test-photo path/to.jpg
just test-video path/to.mp4
just                            # list all recipes
```

- Weights listed in `config.yaml` must exist in `weights/` or the server will not start.
  Fetch them with `just download-models`.
- Env vars come from the root `.env` (`GRPC_HOST`, `GRPC_PORT`).
- Never use `pip install` or a hand-made venv. Add deps with `uv add <pkg>` (`uv add --dev` for
  dev-only tools) and commit `uv.lock`. Keep torch/torchvision on the CPU index; never pull CUDA wheels.

## Layout

The service is the `cogniflex_inference` package in `src/`, installed into `.venv` in editable mode.

- `__main__.py` - entry point: proto generation, then `server.serve`
- `config.py` - frozen dataclass settings from `config.yaml` + env
- `proto.py` - stub generation when `generated/` is missing or stale
- `server.py` - gRPC server setup and model preloading
- `grpc_service.py` - `AnalyzerServicer`, one method per RPC in `analyzer.proto`
- `detectors/` - model wrappers (`text.py`, `photo.py`); video is not implemented
- `preprocessing.py` - runtime preprocessing helpers

Outside the package:

- `scripts/download_models.py` - fetches the models listed in `weights/models.json`
- `scripts/send_*.py`, `scripts/bench_latency.py` - manual gRPC clients, they need a running server
- `weights/` - local model files (gitignored except `.gitkeep` and `models.json`): one folder per model:
  `text/` (weights, `roberta-base` config and tokenizer), `image/` (ResNet weights)

## Rules

- **Type hints on every function and method**, parameters and return type (`-> None` too).
  Use modern syntax: `list[str]`, `dict[str, float]`, `X | None`, `collections.abc` types.
  Add hints to existing functions you touch.
- Detectors expose a small typed API (e.g. `predict_text(text: str) -> tuple[float, str]`) and hide
  framework details. The servicer only validates input, calls a detector and maps the result to
  `AnalyzeReply`.
- Load models once at startup, never per request. Run inference under `torch.inference_mode()` / `torch.no_grad()`
  and keep the shared inference lock when touching non-thread-safe models.
- gRPC errors: set `context.set_code(...)` + `set_details(...)` (`INVALID_ARGUMENT` for bad input,
  `INTERNAL` for failures) and return an empty `AnalyzeReply`; never let exceptions crash the server.
- Logging via `logging`, never `print`. Do not log request payloads (user text, images, videos).
- Paths via `pathlib.Path`, resolved relative to the service root; configurable values go to
  `config.yaml` or env, not constants scattered in code.
- **Never import from `model/`.** If research code is needed in production, port a clean,
  typed version into `src/cogniflex_inference/`.
- Names: `snake_case` modules and functions, `PascalCase` classes, one detector per module.
- Proto changes: edit `../proto/cogniflex/inference/analyzer.proto`, run `just proto`, update the
  servicer and make sure the backend still builds.

## Model weights

- Never commit weights (`*.pth`, `*.safetensors`, `*.onnx`, ...) or downloaded HF caches.
- Each model has its own Hugging Face repo (`cogniflex/text-detector`, `cogniflex/image-detector`), downloaded into
  `weights/<name>/`. Adding or replacing one: upload it there, update the revision in
  `weights/models.json` and the `config.yaml` paths.
- If you do not know where a weights file came from, ask the user instead of guessing.

## Checks before pushing

- `just sync` succeeds and `just run` starts with local weights.
- Exercise changed RPCs with the `just test-*` clients.
- If you add automated tests, use `pytest` (`uv add --dev pytest`) under `tests/`, keep them
  free of real weights.
