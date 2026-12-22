# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app/inference

ENV PYTHONUNBUFFERED=1
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy
ENV PATH="/app/inference/.venv/bin:$PATH"

COPY inference/pyproject.toml inference/uv.lock inference/.python-version ./

RUN uv sync --locked --no-dev --no-install-project

# Models are mounted from the host, never fetch them from Hugging Face
ENV HF_HUB_OFFLINE=1

COPY inference/ .
RUN uv sync --locked --no-dev
COPY proto ../proto

RUN mkdir -p generated && \
    python -m grpc_tools.protoc \
    -I../proto \
    --python_out=./generated \
    --grpc_python_out=./generated \
    ../proto/cogniflex/inference/*.proto

CMD ["python", "-m", "cogniflex_inference"]
