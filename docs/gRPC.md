# Cogniflex inference gRPC API

Describes the gRPC API of the inference service, which analyzes text and images for the backend.

## Contract

The protobuf contract is stored in one place and is the source of truth for both sides:
[`proto/cogniflex/inference/analyzer.proto`](../proto/cogniflex/inference/analyzer.proto).

- The backend generates a Java client from it during the Gradle build.
- The inference service generates Python code into `inference/generated/` on startup or with `just proto`.

Generated files are not committed.

## Methods

Every method returns an `AnalyzeReply`:

| Field | Type | Value |
|---|---|---|
| `class` | `string` | `"human"` or `"ai"` |
| `confidence` | `float` | Confidence in the returned class, `0.0` - `1.0` |

### AnalyzeText

Takes `string text`. A fine-tuned RoBERTa model classifies the first 512 tokens, the rest is ignored.

### AnalyzePhoto

Takes `bytes image_data` with an encoded image. An OpenCV face detector picks one of two ResNet-18
models, which then classifies the whole image:

| Weights | Used when |
|---|---|
| `general.pth` | No face is found |
| `faces.pth` | A face is found |

### AnalyzeVideo

Not implemented. Always returns the `UNIMPLEMENTED` status.

## Errors

| Status | Reason |
|---|---|
| `INVALID_ARGUMENT` | Empty text or image |
| `UNIMPLEMENTED` | Video analysis was requested |
| `INTERNAL` | The model failed to process the input |

## Configuration

The address is set in the root `.env`:

```env
GRPC_HOST=[::]
GRPC_PORT=50051
```

Everything else is in `inference/config.yaml`:

| Setting | Meaning |
|---|---|
| `max_message_mb` | Largest accepted message, 100 MB by default |
| `max_workers` | Threads that handle requests |
| `torch_threads` | CPU threads used by PyTorch, `0` keeps the PyTorch default |
| `max_concurrent_text`, `max_concurrent_photo` | How many requests of each kind are processed at once |
| `models` | Paths to the model files, relative to `inference/` |

The connection is not encrypted and has no authentication, so the port must stay inside a private
network. In Docker Compose only the backend can reach it.

## Try it

With the service [running locally](../inference/README.md#run-locally):

```bash
cd inference
just test-text "text to analyze"
just test-photo path/to/image.jpg
```

The clients connect to `localhost:50051` by default.

## Logs

The service logs the size, duration and result of every request, but never its content.
