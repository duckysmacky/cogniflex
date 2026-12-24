#!/bin/bash
set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
BRANCH="${DEPLOY_BRANCH:-master}"
REGISTRY="${REGISTRY:-}"
REGISTRY_USERNAME="${REGISTRY_USERNAME:-}"
REGISTRY_TOKEN="${REGISTRY_TOKEN:-}"

read_env_value() {
  local key="$1"
  local env_file="$APP_DIR/.env"
  local line value=""

  [[ -f "$env_file" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line#"${line%%[![:space:]]*}"}"
    [[ "$line" == "$key="* ]] || continue
    value="${line#*=}"
    value="${value%$'\r'}"
    value="${value#\"}"
    value="${value%\"}"
    value="${value#\'}"
    value="${value%\'}"
  done < "$env_file"

  printf '%s' "$value"
}

IMAGE_TAG="${IMAGE_TAG:-$(read_env_value IMAGE_TAG)}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
export IMAGE_TAG

HF_TOKEN="${HF_TOKEN:-$(read_env_value HF_TOKEN)}"

log() {
  printf '[deploy] %s\n' "$1"
}

remove_project_images() {
  local repo
  local existing_ref

  # Read only app service images so depends_on services (db, redis) are kept
  while IFS= read -r repo; do
    [[ -z "$repo" ]] && continue

    while IFS= read -r existing_ref; do
      [[ -n "$existing_ref" ]] && docker image rm "$existing_ref" >/dev/null 2>&1 || true
    done < <(docker images "$repo" --format '{{.Repository}}:{{.Tag}}')
  done < <(
    docker compose config --format json \
      | python3 -c 'import json, sys; svcs = json.load(sys.stdin)["services"]; print("\n".join(svcs[s]["image"].rsplit(":", 1)[0] for s in ("backend", "inference")))'
  )
}

cd "$APP_DIR"

log "Deploying Cogniflex from branch '$BRANCH' in '$APP_DIR'"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  log "Error: '$APP_DIR' is not a git repository"
  exit 1
fi

CURRENT_BRANCH="$(git branch --show-current || true)"
if [[ -n "$CURRENT_BRANCH" && "$CURRENT_BRANCH" != "$BRANCH" ]]; then
  log "Checking out branch '$BRANCH' from '$CURRENT_BRANCH'"
  git checkout "$BRANCH"
fi

log "Fetching latest changes"
git fetch origin "$BRANCH"
git reset --hard "origin/$BRANCH"

if [[ -n "$REGISTRY" && -n "$REGISTRY_USERNAME" && -n "$REGISTRY_TOKEN" ]]; then
  log "Logging into container registry '$REGISTRY'"
  printf '%s' "$REGISTRY_TOKEN" | docker login "$REGISTRY" --username "$REGISTRY_USERNAME" --password-stdin
fi

# Free the old images first so old and new never share the disk
log "Stopping app services and removing old images"
docker compose rm -sf backend inference
remove_project_images
docker image prune -f

log "Downloading models"
# uv installs to ~/.local/bin, which non-interactive SSH shells may not search
PATH="$HOME/.local/bin:$PATH" HF_TOKEN="$HF_TOKEN" uv run inference/scripts/download_models.py

log "Pulling images with tag '$IMAGE_TAG'"
docker compose pull

log "Recreating services and waiting for them to become healthy"
if ! docker compose up -d --force-recreate --no-build --wait --wait-timeout 300; then
  log "Error: services did not become healthy"
  docker compose ps
  docker compose logs --tail 50 backend inference
  exit 1
fi

log "Removing dangling images"
docker image prune -f

log "Deployment complete"
