# Cogniflex backend

REST API of Cogniflex. It accepts text and images, runs the analysis and returns a verdict with a confidence score and the evidence behind it. Built with Java 25 and Spring Boot 4.

## How it works

1. **Validation** - checks size limits and detects the real file format from its content.
2. **Preprocessing** - text is normalized, split into sentences and words, and its language is detected.
3. **Analysis** - static rules and the ML model (through the [inference service](../inference/README.md)) run in parallel.
4. **Fusion** - for text, the final score is 75% static rules and 25% model. For images it is the model alone.

Nothing you send is stored. PostgreSQL and Redis are part of the stack for upcoming features such as accounts and caching.

## API

| Endpoint | Body |
|---|---|
| `POST /api/analyze/text` | JSON: `{"text": "..."}` |
| `POST /api/analyze/media` | `multipart/form-data` with a `file` field |

Images can be PNG, JPEG, GIF, BMP or WebP. Response:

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

`verdict` is `human` or `ai`, and `confidence` (0 to 1) is how sure the service is of that verdict. `evidence` is empty for images.

Most errors look like `{"timestamp": "...", "error": "TEXT_TOO_SHORT", "message": "..."}`:

| Status | Reason |
|---|---|
| 400 | Unreadable upload or broken image |
| 413 | Text, file or image dimensions over the limit |
| 415 | Unsupported format, or content that does not match the declared type |
| 422 | Text is too short |
| 429 | Too many requests from one IP (100 per minute), no response body |
| 501 | Video, which is not supported yet |
| 503 | Inference service is unavailable |

## Configuration

Set through environment variables or the root `.env`:

| Variable | Default | Meaning |
|---|---|---|
| `BACKEND_PORT` | `8080` | API port |
| `MANAGEMENT_PORT` | `8081` | Internal port for health checks, do not expose it |
| `DB_HOST`, `DB_PORT`, `DB_NAME` | `localhost`, `5432`, `cogniflex` | PostgreSQL address |
| `DB_USER`, `DB_PASSWORD` | - | PostgreSQL credentials, required |
| `REDIS_HOST`, `REDIS_PORT` | `localhost`, `6379` | Redis address |
| `INFERENCE_HOST`, `INFERENCE_PORT` | `localhost`, `50051` | Inference service address |
| `INPUT_MIN_WORDS` | `40` | Shortest accepted text |
| `INPUT_MAX_TEXT_CHARACTERS` | `50000` | Longest accepted text |
| `INPUT_MAX_IMAGE_SIZE` | `10MB` | Largest image file |
| `INPUT_MAX_IMAGE_PIXELS` | `50000000` | Largest image by pixel count |

Rule weights and thresholds are in [`static-analysis-config.yml`](src/main/resources/analysis/static-analysis-config.yml). Health checks are at `/health/liveness` and `/health/readiness` on the management port.

