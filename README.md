# Cogniflex Service

Backend REST API, gRPC inference server, and shared Protobuf contracts for [Cogniflex](https://github.com/cogniflex-ai) AI-generated content detection.

[![Version](https://img.shields.io/github/v/release/cogniflex-ai/service?include_prereleases&label=version)](https://github.com/cogniflex-ai/service/releases)
[![Backend Tests](https://img.shields.io/github/actions/workflow/status/cogniflex-ai/service/backend-tests.yml?branch=dev&label=backend%20tests)](https://github.com/cogniflex-ai/service/actions/workflows/backend-tests.yml)
[![License](https://img.shields.io/github/license/cogniflex-ai/service)](LICENSE)

## Architecture

Each item is processed through static rules and/or dynamic ML inference, then fused into a probabilistic verdict (`human` or `ai`) with a confidence score:

- **Static analysis** - deterministic rules over text content, returning matched rules as evidence.
- **Dynamic analysis** - ML models served over gRPC returning class and confidence.
- **Fusion** - combines static and dynamic results for text; uses the model output alone for images.

## API

| Endpoint | Body |
|---|---|
| `POST /api/analyze/text` | JSON: `{"text": "..."}` (at least 40 words) |
| `POST /api/analyze/media` | `multipart/form-data` with a `file` field (PNG, JPEG, GIF, BMP, WebP) |

```bash
curl http://127.0.0.1:8080/api/analyze/text \
  -H 'Content-Type: application/json' \
  -d '{"text": "At least 40 words of text to analyze..."}'

curl http://127.0.0.1:8080/api/analyze/media -F 'file=@picture.jpg'
```

```json
{
  "verdict": "ai",
  "confidence": 0.87,
  "evidence": [
    {
      "ruleCode": "T11_AI_PHRASES",
      "confidence": 0.6,
      "matchedValue": "plays a crucial role",
      "explanation": "AI transition/cliche phrase"
    }
  ]
}
```

The public instance at `https://cogniflex.nikdor.xyz` exposes the same endpoints with no API key required (rate-limited to 100 requests per minute per IP). The API is unversioned and may change between releases. See [backend/README.md](backend/README.md) for limits, error codes, and environment variables.

## Models

Model weights are not committed to Git. They are hosted under the [cogniflex Hugging Face organization](https://huggingface.co/cogniflex) and pinned by revision in [`inference/weights/models.json`](inference/weights/models.json).

| Model | Content | Base architecture |
|---|---|---|
| [cogniflex/litmus-text-en](https://huggingface.co/cogniflex/litmus-text-en) | English text (first 512 tokens) | DeBERTa-v3 |
| [cogniflex/sepia-image](https://huggingface.co/cogniflex/sepia-image) | Images (resized to 224x224) | PE-Core ViT-B/16 |

Training code and evaluation details live in [cogniflex-ai/training](https://github.com/cogniflex-ai/training).

## Self-hosting with Docker Compose

The stack runs four services defined in [`docker-compose.yml`](docker-compose.yml): `db` (PostgreSQL 18), `redis` (Redis 8), `backend`, and `inference`.

### Build from source

```bash
git clone https://github.com/cogniflex-ai/service.git
cd service

cp .env.example .env                              # then set DB_PASSWORD in .env
uv run inference/scripts/download_models.py       # downloads pinned weights from Hugging Face
docker compose up --build -d
```

Once healthy, the REST API is available at `http://127.0.0.1:8080`. The management port (`8081` by default) is used for internal health checks and is not published by Compose.

### Use prebuilt images

Each release publishes images to GHCR (`ghcr.io/cogniflex-ai/cogniflex-backend` and `ghcr.io/cogniflex-ai/cogniflex-inference`). Check out the matching release tag and run:

```bash
export IMAGE_TAG=<version>    # for example 0.2.2, defaults to latest
docker compose pull backend inference
docker compose up --no-build -d
```

Put `backend` behind a reverse proxy with HTTPS before exposing it to the internet. To point the browser extension at your instance, download the latest build from [extension releases](https://github.com/cogniflex-ai/extension/releases/latest) and update **Server address** in its settings.

## Local development

- **Backend**: see [backend/README.md](backend/README.md) for API details, configuration, and running with Gradle.
- **Inference**: see [inference/README.md](inference/README.md) for `just` recipes, model downloads, and gRPC test commands.
- **Protobuf**: update `proto/cogniflex/inference/` carefully so both `backend` and `inference` continue to build and pass checks.

## Contributing

Report bugs and feature requests in [issues](https://github.com/cogniflex-ai/service/issues). For code changes, branch from `dev` and open a pull request into `dev`. See [REVIEW.md](REVIEW.md) for review guidelines.
