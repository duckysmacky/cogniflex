# AGENTS.md

Instructions for AI agents working in the Cogniflex repository. `CLAUDE.md` is a symlink to this file.
Each service has its own `AGENTS.md` - read it before touching that directory.

## What Cogniflex is

An AI detection service: it estimates how likely text and images are AI-generated and returns a
probabilistic verdict, never an absolute claim. The main client is a browser extension; the REST API
and the published models can also be used directly.

Every item goes through two analysis paths whose results are fused into one verdict:
- **Static** - deterministic rules over the content -> evidence + score. Only text has rules so far.
- **Dynamic** - ML models served by the inference service over gRPC -> class + confidence.

Not implemented yet: video analysis (requests are rejected as unsupported) and the website (bare shell).

## Repository map

| Path | What | Stack |
|---|---|---|
| `backend/` | REST API and analysis pipeline | Java 25, Spring Boot 4, Gradle |
| `inference/` | gRPC model-serving service | Python 3.12, uv, just, PyTorch (CPU) |
| `model/` | Research, training, evaluation (not deployed) | Python, Jupyter |
| `extension/` | Chrome extension (Manifest V3) | React 19, TypeScript, Vite, yarn |
| `frontend/` | Website shell (not in Docker Compose) | React 19, TypeScript, Vite, yarn |
| `proto/cogniflex/inference/` | gRPC contract, single source of truth | Protobuf 3 |
| `docs/` | Documentation and research for **humans** | Markdown |
| `.context/` | Notes for **agents**, created when needed | Markdown |

## Architecture

- `inference` never calls the backend and never imports from `model/`.
- Extension content scripts never call the backend directly, only through the background service worker.
- Backend and inference generate code from `proto/` at build time. A proto change must keep both
  working in the same PR.
- Model files live in the `cogniflex/*` Hugging Face repos, pinned in `inference/weights/models.json`.
- Full stack: `docker compose up --build`. Config comes from the root `.env` (template: `.env.example`).

## Git workflow

Never commit to `master` or `dev` directly. All work goes through a PR into `dev`;
`dev -> master` is done only by maintainers.

1. Branch from fresh `dev` as `<prefix>/<short-kebab-description>`. Prefixes: `feature/`, `fix/`,
   `refactor/`, `chore/` (deps, build), `docs/`, `release/` (maintainers).
2. When behind, `git rebase origin/dev`. Use `git push --force-with-lease` only on your own branch.
3. Commits: small, one logical change each. Title in English, imperative, capitalized, no period,
   <= 50 chars (`Fix crash on empty image`). Add a body only to explain "why".
4. Stage files by name, not `git add .`; check `git diff --staged` first.
5. Before pushing, run the affected service's checks and compare the diff with `REVIEW.md`.
6. PR: same title rules (it becomes the squash commit), description with what/why/how to test,
   issue reference in the body (`Closes #123`). One PR = one task.
7. Do not merge PRs, approve your own work, delete remote branches or push release tags.

Worktrees go to `.worktrees/<branch-name-with-dashes>`.

## Guardrails

- **Never commit** secrets (`.env`, tokens, keys), model weights, datasets, archives, generated code
  or build output. Document where a large file comes from in the service's `README.md`; if you do not
  know, ask the user.
- **Privacy.** Never log analyzed content (text, page content, images, videos).
- **Scope.** Change only what the task needs. No repo-wide reformatting, no unrelated renames.
- **CI, release, deploy and Docker** files are edited only when the task is about them.
- Reproduce a bug before fixing it. Read the code and existing tests before changing them.
- Code, comments, identifiers, commits and PR titles are in English.

## Documentation

- `README.md` files are for humans: English, short, no agent rules. Update them in the same PR when
  setup, configuration, API or user-visible behavior changes.
- `AGENTS.md` files change only after a critical change to the repo, or when asked. Keep them lean.
- Edit `docs/` only when asked. Agent notes go to `.context/`.

## Tools

- Project skills live in `.agents/skills/` (symlinked into `.claude/` and `.codex/`).
- **graphify**: if `graphify-out/graph.json` exists, run `graphify query "<question>"` before broad
  grep or file browsing; `graphify path "<A>" "<B>"` and `graphify explain "<concept>"` for details.
  Run `graphify update .` after modifying code.

