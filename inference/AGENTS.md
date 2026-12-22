# inference/AGENTS.md

Python gRPC service that serves the ML models to the backend. Read the root `AGENTS.md` first.

## Commands

```bash
cd inference
just sync                       # install dependencies into .venv
just download-models            # fetch model files into weights/
just run                        # gRPC server on $GRPC_HOST:$GRPC_PORT (default [::]:50051)
just proto                      # regenerate gRPC stubs (the server also does this when stale)
just test-text "some text"      # manual client, needs a running server
just test-photo path/to.jpg
```

- The server does not start without the model files listed in `config.yaml`.
- Dependencies: `uv add <pkg>` and commit `uv.lock`. Never `pip install`. Keep torch and torchvision on
  the CPU-only index, never pull CUDA wheels.

## Layout

The service is the `cogniflex_inference` package in `src/`:

- `__main__.py` - entry point; `config.py` - settings from `config.yaml` + env
- `proto.py` - stub generation into `generated/` (gitignored)
- `server.py` - gRPC server setup and model loading
- `grpc_service.py` - `AnalyzerServicer`, one method per RPC. `AnalyzeVideo` returns `UNIMPLEMENTED`
- `detectors/` - model wrappers (`text.py`, `photo.py`); `preprocessing.py` - helpers

Outside the package: `scripts/` (model download, manual clients, latency benchmark) and `weights/`
(only `models.json` and `.gitkeep` are committed).

## Rules

- **Type hints on every function**, parameters and return type, in modern syntax (`list[str]`, `X | None`).
- One detector per module, with a small typed API that hides framework details. The servicer only
  validates input, calls a detector and maps the result to `AnalyzeReply`.
- Load models once at startup, never per request. Run inference without gradients.
- Requests run concurrently: `grpc_service.py` bounds them with a semaphore per model family
  (`max_concurrent_*` in `config.yaml`). Guard non-thread-safe objects with their own lock, as
  `detectors/text.py` does for the tokenizer.
- Errors: set the gRPC code and details (`INVALID_ARGUMENT`, `INTERNAL`) and return an empty
  `AnalyzeReply`. Never let an exception crash the server, never fabricate a verdict.
- Use `logging`, never `print`. Never log request payloads.
- Resolve paths with `pathlib` from the service root; configurable values go to `config.yaml` or env.
- **Never import from `model/`.** Port a clean, typed version instead.
- Proto changes: edit `../proto/cogniflex/inference/analyzer.proto`, run `just proto`, update the
  servicer and check that the backend still builds.

## Models

- Never commit weights or Hugging Face caches.
- To add or replace a model: upload it to its `cogniflex/*` Hugging Face repo, set the new commit hash
  as `revision` in `weights/models.json`, update paths in `config.yaml` and the README table.

## Checks before pushing

There are no automated tests yet. `just sync` must succeed, `just run` must start with real weights,
and changed RPCs must be exercised with the `just test-*` clients. New tests use `pytest` under
`tests/` and must not need real weights.

