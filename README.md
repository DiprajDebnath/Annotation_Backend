# CSI Cross-Cultural Annotation Backend

FastAPI + SQLAlchemy 2.0 (async) + Alembic + PostgreSQL backend for building an **intra-lingual cross-cultural text adaptation** dataset.

Annotators take a source sentence containing Culture-Specific Items (CSIs), tag each CSI span with a project-configured category and adaptation strategy, provide the equivalent CSI in their target culture, and write the adapted sentence. Reviewers/admins can then approve or request revisions, and datasets can be exported as streaming JSONL or JSON.

## Features

- **JWT Authentication & Role-Based Access Control (RBAC)**:
  - `bcrypt` password hashing + HS256 JWT Bearer authentication (`/api/v1/auth/register`, `/login`, `/me`, `/change-password`)
  - First registered user automatically becomes `admin`; subsequent self-registrations become `annotator`; `scripts/create_admin.py` provides CLI admin creation/promotion
  - Role enforcement across all `/api/v1/*` endpoints (`admin`, `reviewer`, `annotator`), including ownership checks on submissions and blind-mode protection on voting
- **Configurable CSI taxonomy per project** (`projects` & `csi_categories`): define custom CSI categories (e.g., `festival`, `food`, `sports`) with color codes and display ordering.
- **Source sentence management & annotation queue** (`source_sentences`): single and bulk sentence import (up to 5,000 per request) and a `/sentences/next` endpoint returning the next unannotated sentence per `(annotator_id, target_culture)`.
- **Cultural adaptation submissions & CSI span annotations** (`adaptation_submissions` & `csi_annotations`):
  - One submission per `(source_sentence, annotator, target_culture)`
  - Automatic `source_span_text` slicing and verification against `source_start_char:source_end_char`
  - Optional target span alignment (`target_start_char`, `target_end_char`) against `adapted_text`
  - Atomic replacement of all CSI annotations via `PATCH /api/v1/submissions/{id}` or granular add/patch/delete per span
  - Review workflow (`draft` -> `submitted` -> `approved` / `needs_revision`) restricted to `reviewer` or `admin` users
- **Blind A/B Candidate Annotation Voting** (`annotation_candidates` & `candidate_votes`):
  - Import paired CSI annotation outputs from multiple model/JSONL sources (e.g., `gemma4_31b`, `qwen36`) via JSON/JSONL API endpoints or `scripts/import_candidates.py`
  - Present candidates in deterministic per-`(sentence_id, voter_id)` blind A/B order with `candidate`, `tie`, and `neither` vote options
  - Auto-resolve winning annotations by highest vote count (with configurable `min_votes` and reviewer/admin manual tie-breaking via `/voting/resolve`)
  - Expose winning `csi_items` in `/sentences/next?voted_only=true`, `/sentences/{id}`, `/export`, and `/voting/export`
- **Dataset export**: streaming JSONL (`format=jsonl`) or JSON (`format=json`) filtered by `target_culture` and `status` (plus `/voting/export` for winning CSI sets).

## Project Structure

```text
Annotation_Backend/
├── alembic/
│   ├── env.py
│   └── versions/
│       ├── 0001_initial_schema.py
│       ├── 0002_add_candidate_voting.py
│       └── 0003_add_user_password_hash.py
├── app/
│   ├── api/
│   │   ├── deps.py
│   │   └── v1/
│   │       ├── auth.py
│   │       ├── export.py
│   │       ├── projects.py
│   │       ├── sentences.py
│   │       ├── submissions.py
│   │       ├── users.py
│   │       └── voting.py
│   ├── core/
│   │   ├── config.py
│   │   └── security.py
│   ├── db/
│   │   ├── base.py
│   │   └── session.py
│   ├── models/
│   │   ├── annotation.py
│   │   ├── project.py
│   │   ├── user.py
│   │   └── voting.py
│   ├── schemas/
│   │   ├── auth.py
│   │   ├── common.py
│   │   ├── project.py
│   │   ├── sentence.py
│   │   ├── submission.py
│   │   ├── user.py
│   │   └── voting.py
│   └── services/
│       ├── validation.py
│       └── voting.py
├── scripts/
│   ├── create_admin.py
│   └── import_candidates.py
├── tests/
│   ├── conftest.py
│   ├── test_api_workflow.py
│   ├── test_auth_rbac.py
│   ├── test_validation.py
│   └── test_voting_workflow.py
├── alembic.ini
├── docker-compose.yml
├── docker-entrypoint.sh
├── Dockerfile
├── .dockerignore
└── pyproject.toml
```

## Quickstart (Local Development)

### 1. Start PostgreSQL

```bash
cd Annotation_Backend
cp .env.example .env
docker compose up -d postgres
```

### 2. Install dependencies and run migrations

```bash
uv sync --extra dev
uv run alembic upgrade head
```

### 3. Run the API server

```bash
uv run uvicorn app.main:app --reload
```

## Deploying to Another System (Docker Compose)

`Dockerfile` and `docker-compose.yml` run both **PostgreSQL 16** and the **FastAPI API** container, automatically applying `alembic upgrade head` on startup via `docker-entrypoint.sh`.

**Prerequisites on the target machine:** Docker Engine and Docker Compose (`docker compose version`).

### 1. Copy the project to the target system

From the source machine, copy `Annotation_Backend/` (excluding local `.venv` and caches):

```bash
rsync -avz --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' --exclude '.ruff_cache' \
  /path/to/Annotation_Backend \
  <user>@<target-host>:~/
```

*(Optional — only if you want to import via CLI on the target server)* also copy the two candidate JSONL files:

```bash
scp /path/to/csi_gemma4_31b_results.jsonl \
    /path/to/csi_qwen36_results.jsonl \
    <user>@<target-host>:~/
```

### 2. Configure `.env` on the target system

```bash
ssh <user>@<target-host>
cd ~/Annotation_Backend
cp .env.example .env
```

Edit `.env` and set production values:
- `POSTGRES_PASSWORD=<strong-password>`
- `JWT_SECRET_KEY=<long-random-secret-at-least-32-chars>`
- `CORS_ORIGINS=["http://localhost:3000","http://localhost:5173","http://<frontend-host>:3000"]` (JSON array containing all allowed frontend origins)
- `API_PORT=8000` (change if port `8000` is already in use)

### 3. Build and start PostgreSQL + FastAPI

```bash
docker compose up -d --build
```

Verify containers and health:

```bash
docker compose ps
docker compose logs -f api
curl http://localhost:8000/health
```

Expected `/health` output: `{"status":"ok","database":"ok"}`. OpenAPI docs are served at `http://<target-host>:8000/docs`.

### 4. Create an initial admin user and project

Register the first user (which automatically becomes `admin`) via `/api/v1/auth/register` (or create one via `scripts/create_admin.py`), then use the returned `access_token` as a `Bearer` token to create a project:

```bash
# 1. Register the first user (bootstrapped as admin) and capture the JWT token
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "username": "admin",
    "email": "admin@example.org",
    "display_name": "Admin",
    "password": "StrongPassword123!"
  }' | python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

# 2. Create a project (note the returned "id" as <PROJECT_UUID>)
curl -s -X POST http://localhost:8000/api/v1/projects \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "CSI Annotation Project",
    "language_code": "en",
    "source_culture": "American"
  }'
```

*(Alternatively, create or promote an admin directly via CLI: `docker compose exec api uv run --no-sync python scripts/create_admin.py --username admin --email admin@example.org --password "StrongPassword123!"`.)*

### 5. (Optional) Import paired JSONL candidate files into the container

If you copied the `.jsonl` files in Step 1, run the CLI importer inside the running `api` container (alternatively, upload them over HTTP via `POST /api/v1/projects/<PROJECT_UUID>/candidates/import-jsonl`):

```bash
docker compose cp ~/csi_gemma4_31b_results.jsonl api:/tmp/gemma.jsonl
docker compose cp ~/csi_qwen36_results.jsonl api:/tmp/qwen.jsonl

docker compose exec api uv run --no-sync python scripts/import_candidates.py \
  --project-id <PROJECT_UUID> \
  --source gemma4_31b=/tmp/gemma.jsonl \
  --source qwen36=/tmp/qwen.jsonl \
  --create-missing-categories
```

### 6. Maintenance commands

```bash
# Stop containers (preserves Postgres volume data)
docker compose down

# Rebuild and restart after code or .env changes
docker compose up -d --build

# Check current Alembic migration revision
docker compose exec api uv run --no-sync alembic current
```

## Updating an Existing Server (Preserving Database Data)

> **Important:**
> - Never run `docker compose down -v` (`-v` deletes the `postgres_data` volume).
> - Keep the project directory named `Annotation_Backend` so Docker Compose reuses the same `postgres_data` volume.

### If the server was previously copied without `.git` (one-time switch to Git)

```bash
cd ~/Annotation_Backend
docker compose down

cd ~
mv Annotation_Backend Annotation_Backend.bak
git clone https://github.com/<username>/Annotation_Backend.git Annotation_Backend
cp Annotation_Backend.bak/.env Annotation_Backend/.env
```

### If the server is already a `git clone`

```bash
cd ~/Annotation_Backend
git pull origin main
```

### Ensure `JWT_SECRET_KEY`, rebuild, and verify

```bash
cd ~/Annotation_Backend
grep -q "^JWT_SECRET_KEY=" .env || echo "JWT_SECRET_KEY=$(openssl rand -hex 32)" >> .env

docker compose up -d --build
docker compose exec api uv run --no-sync alembic current
curl http://localhost:8000/health
```

If the database already had users created before JWT authentication was added (`0003_add_user_password_hash`), set/promote an admin password via CLI:

```bash
docker compose exec api uv run --no-sync python scripts/create_admin.py \
  --username admin \
  --email admin@example.org \
  --password "StrongPassword123!"
```

*(Once verified, remove the old backup if created: `rm -rf ~/Annotation_Backend.bak`.)*

## Git & GitHub Workflow

### First-time setup & push

```bash
cd Annotation_Backend
git init -b main
git config user.name "Your Name"
git config user.email "you@example.com"
git add .
git commit -m "Initial commit: CSI Annotation Backend"
```

Authenticate with GitHub CLI (recommended — avoids HTTPS `403` token/password errors):

```bash
gh auth login
gh auth setup-git
```

Create or link the remote repository and push:

```bash
# Option A: create a new GitHub repo and push
gh repo create Annotation_Backend --private --source=. --remote=origin --push

# Option B: push to an existing empty GitHub repo
git remote add origin https://github.com/<username>/<repo>.git
git push -u origin main
```

> **Note:** If pushing over HTTPS without `gh`, enter a GitHub **Personal Access Token** (not your account password) with `repo` scope (classic PAT) or `Contents: Read and write` on the repository (fine-grained PAT).

### Subsequent pushes

```bash
git status
git add .
git commit -m "Describe your update"
git push
```

Interactive OpenAPI docs are available at `http://localhost:8000/docs` and health check at `GET /health`.

For full architecture, ER schema, state machines, validation rules, and system design, see [docs/SYSTEM_DOCUMENTATION.md](docs/SYSTEM_DOCUMENTATION.md). For full request/response examples and endpoint reference, see [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md).

## API Endpoints (`/api/v1`)

| Group | Method & Path | Who Can Call | Key Inputs | Use / Purpose |
| --- | --- | --- | --- | --- |
| **Health** | `GET /health` | Public | — | Check API status and PostgreSQL connectivity (`SELECT 1`) for Docker/load-balancer health probes. |
| **Auth** | `POST /api/v1/auth/register` | Public | `username`, `email`, `display_name`, `password`, `cultural_background?` | Self-register an account and get a JWT `access_token`. First user in DB becomes `admin`; all others become `annotator`. |
| **Auth** | `POST /api/v1/auth/login` | Public | `username_or_email`, `password` | Authenticate with username or email and receive a JWT `access_token` + user profile. |
| **Auth** | `GET /api/v1/auth/me` | Any authenticated | Bearer JWT | Fetch the currently logged-in user's profile (`id`, `role`, etc.) on app startup/refresh. |
| **Auth** | `POST /api/v1/auth/change-password` | Any authenticated | `current_password`, `new_password` | Change the currently logged-in user's password. |
| **Users** | `POST /api/v1/users` | `admin` | `username`, `email`, `display_name`, `password`, `role`, `cultural_background?` | Create a new user account with an explicit role (`admin`, `reviewer`, `annotator`). |
| **Users** | `GET /api/v1/users` | `reviewer`, `admin` | `?role=&is_active=&limit=&offset=` | List users with optional role and active-status filters. |
| **Users** | `GET /api/v1/users/{user_id}` | Self, `reviewer`, `admin` | `user_id` | View a user's profile (`annotator` can only fetch their own ID). |
| **Users** | `PATCH /api/v1/users/{user_id}` | Self (profile) / `admin` (all) | `display_name?`, `cultural_background?`, `role?`, `is_active?` | Update profile fields (self) or change `role`/`is_active` and other users (`admin` only). |
| **Projects** | `POST /api/v1/projects` | `admin` | `name`, `description?`, `language_code`, `source_culture?`, `csi_categories?` | Create an annotation project and optionally seed its CSI category taxonomy atomically. |
| **Projects** | `GET /api/v1/projects` | Any authenticated | `?limit=&offset=` | List all annotation projects. |
| **Projects** | `GET /api/v1/projects/{project_id}` | Any authenticated | `project_id` | Fetch a project's metadata along with its configured `csi_categories`. |
| **Projects** | `PATCH /api/v1/projects/{project_id}` | `admin` | `name?`, `description?`, `language_code?`, `source_culture?` | Update project metadata. |
| **Projects** | `DELETE /api/v1/projects/{project_id}` | `admin` | `project_id` | Delete a project and cascade-delete all its categories, sentences, candidates, votes, and submissions. |
| **Categories** | `POST /api/v1/projects/{project_id}/categories` | `admin` | `name`, `code`, `description?`, `color_hex?`, `display_order?` | Add a new CSI category to a project. |
| **Categories** | `GET /api/v1/projects/{project_id}/categories` | Any authenticated | `project_id` | List a project's CSI categories ordered by `display_order` and `name`. |
| **Categories** | `PATCH /api/v1/projects/{project_id}/categories/{category_id}` | `admin` | `name?`, `code?`, `description?`, `color_hex?`, `display_order?` | Edit an existing CSI category's label, code, color, or order. |
| **Categories** | `DELETE /api/v1/projects/{project_id}/categories/{category_id}` | `admin` | `project_id`, `category_id` | Remove an unused CSI category (`409` if any `CSIAnnotation` references it). |
| **Sentences** | `POST /api/v1/projects/{project_id}/sentences` | `admin` | `external_id?`, `text`, `source_culture?`, `metadata_json?` | Add a single source sentence to a project. |
| **Sentences** | `POST /api/v1/projects/{project_id}/sentences/bulk` | `admin` | `sentences[]` (1–5,000 items) | Bulk-import source sentences into a project preserving import order. |
| **Sentences** | `GET /api/v1/projects/{project_id}/sentences` | Any authenticated | `?status=&voting_status=&voted_only=&source_culture=&search=&limit=&offset=` | Browse/search sentences in a project, including each sentence's `winning_candidate` if resolved. |
| **Sentences** | `GET /api/v1/projects/{project_id}/sentences/next` | Any authenticated | `?target_culture=&annotator_id?=&voted_only=&voting_status=` | **Stage 2 queue:** fetch the next unadapted sentence for `(annotator, target_culture)`; with `voted_only=true`, returns only voting winners with `winning_candidate.csi_items`. |
| **Sentences** | `GET /api/v1/sentences/{sentence_id}` | Any authenticated | `sentence_id` | Fetch a single source sentence and its `winning_candidate` summary. |
| **Sentences** | `PATCH /api/v1/sentences/{sentence_id}` | `admin` | `external_id?`, `text?`, `source_culture?`, `metadata_json?`, `status?` | Update sentence fields or mark it `archived`/`completed`. |
| **Sentences** | `DELETE /api/v1/sentences/{sentence_id}` | `admin` | `sentence_id` | Permanently delete a sentence and all its candidates, votes, and submissions. |
| **Voting** | `POST /api/v1/projects/{project_id}/candidates/import` | `admin` | `source_name`, `records[]`, `create_missing_categories?`, `auto_resolve_identical?` | Import a JSON batch of pre-annotated CSI candidates from one model/source, matching sentences by `external_id`/`text`. |
| **Voting** | `POST /api/v1/projects/{project_id}/candidates/import-jsonl` | `admin` | `source_name`, `jsonl_content`, `create_missing_categories?`, `auto_resolve_identical?` | Same as above, parsing raw `.jsonl` file text directly. |
| **Voting** | `GET /api/v1/projects/{project_id}/voting/next` | Any authenticated (`blind=false` needs `reviewer`/`admin`) | `?voter_id?=&unresolved_only=&include_tied=&blind=` | **Stage 1 queue:** fetch the next sentence with 2+ candidates not yet voted on by this user, with blinded/shuffled `Option A` / `Option B`. |
| **Voting** | `GET /api/v1/sentences/{sentence_id}/voting` | Any authenticated (`blind=false` needs `reviewer`/`admin`) | `?voter_id?=&blind=` | Fetch the voting prompt for a specific sentence (includes `existing_vote` if the user already voted). |
| **Voting** | `POST /api/v1/sentences/{sentence_id}/votes` | Any authenticated | `choice` (`candidate`/`tie`/`neither`), `candidate_id?`, `voter_id?`, `comment?`, `min_votes?` | Cast or update a user's vote; recalculates tallies and auto-resolves `winning_candidate_id` on highest vote count. |
| **Voting** | `GET /api/v1/sentences/{sentence_id}/voting/results` | `reviewer`, `admin` | `sentence_id` | View unblinded candidate `source_name`s, per-candidate vote counts, winner, and individual votes. |
| **Voting** | `POST /api/v1/sentences/{sentence_id}/voting/resolve` | `reviewer`, `admin` | `winning_candidate_id`, `resolved_by_id?` | Manually break a tie or override the winning candidate for a sentence. |
| **Voting** | `GET /api/v1/projects/{project_id}/voting/stats` | Any authenticated | `project_id` | View project-wide voting progress (`pending`/`tied`/`resolved`) and per-source win & vote totals. |
| **Voting** | `GET /api/v1/projects/{project_id}/voting/export` | `reviewer`, `admin` | `?format=jsonl\|json&resolved_only=` | Export winning Stage 1 CSI annotations (`csi_items`, `winning_source`, vote counts) as JSONL or JSON. |
| **Submissions** | `POST /api/v1/submissions` | Any authenticated | `source_sentence_id`, `target_culture`, `adapted_text?`, `notes?`, `submit`, `csi_annotations[]`, `annotator_id?` | Create a cultural adaptation draft or submit it (`submit=true` requires `adapted_text`) with validated CSI spans. |
| **Submissions** | `GET /api/v1/submissions` | Any authenticated (scoped) | `?project_id=&source_sentence_id=&annotator_id=&target_culture=&status=&limit=&offset=` | List adaptation submissions (`annotator` sees only their own; `reviewer`/`admin` see all). |
| **Submissions** | `GET /api/v1/submissions/{submission_id}` | Owner, `reviewer`, `admin` | `submission_id` | Fetch a single adaptation submission and all its `csi_annotations`. |
| **Submissions** | `PATCH /api/v1/submissions/{submission_id}` | Owner, `admin` | `adapted_text?`, `notes?`, `submit?`, `csi_annotations?` | Update adapted text/notes, toggle `draft`/`submitted`, or atomically replace all CSI span annotations. |
| **Submissions** | `POST /api/v1/submissions/{submission_id}/review` | `reviewer`, `admin` | `status` (`approved` / `needs_revision`), `review_comment?`, `reviewed_by_id?` | Approve a submitted adaptation or send it back for revision (`409` on `draft` submissions). |
| **Submissions** | `DELETE /api/v1/submissions/{submission_id}` | Owner, `admin` | `submission_id` | Delete an adaptation submission and its CSI annotations. |
| **CSI Spans** | `POST /api/v1/submissions/{submission_id}/annotations` | Owner, `admin` | `CSIAnnotationInput` | Append a single CSI span (`category_id`, source/target offsets, `equivalent_csi`, strategy) to a submission. |
| **CSI Spans** | `PATCH /api/v1/submissions/{submission_id}/annotations/{annotation_id}` | Owner, `admin` | `CSIAnnotationPatch` | Partially update one CSI span (re-slices `source_span_text` automatically if offsets change). |
| **CSI Spans** | `DELETE /api/v1/submissions/{submission_id}/annotations/{annotation_id}` | Owner, `admin` | `submission_id`, `annotation_id` | Remove a single CSI span from a submission. |
| **Export** | `GET /api/v1/projects/{project_id}/export` | `reviewer`, `admin` | `?format=jsonl\|json&target_culture=&status=` | Export the final Stage 2 adapted dataset (source/adapted text, `winning_source`, annotator info, and CSI spans) as streaming JSONL or JSON. |

## Running Tests & Linter

Tests use an in-memory SQLite (`aiosqlite`) database per test and do not require a running PostgreSQL instance:

```bash
cd Annotation_Backend
.venv/bin/pytest -v
.venv/bin/ruff check .
```

## Changelog / Record of Updates

### 2026-12-05 — JWT Authentication & Role-Based Access Control (RBAC)
- **Dependencies & Security (`app/core/security.py`, `app/core/config.py`)**:
  - Added `pyjwt` and `bcrypt` for password hashing and HS256 JWT access tokens (`JWT_SECRET_KEY`, `JWT_ALGORITHM`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`).
- **Database Schema (`0003_add_user_password_hash.py`)**:
  - Added `password_hash` column to `users`.
- **Auth API & CLI (`app/api/v1/auth.py`, `app/schemas/auth.py`, `scripts/create_admin.py`)**:
  - Added `POST /api/v1/auth/register` (bootstraps the first user as `admin`, subsequent self-registrations as `annotator`), `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, and `POST /api/v1/auth/change-password`.
  - Added `scripts/create_admin.py` for CLI admin creation/promotion.
- **Role Enforcement Across Endpoints (`app/api/deps.py` & `app/api/v1/*.py`)**:
  - Added `get_current_user`, `require_admin`, `require_reviewer_or_admin`, and `resolve_acting_user_id`.
  - Restricted project/category/sentence/candidate-import mutations and user creation/role updates to `admin`; submission reviews, manual tie-breaks, unblinded voting results/exports, and dataset exports to `reviewer`/`admin`; and submission reads/edits/deletes to owners or `reviewer`/`admin` as appropriate.
- **Tests**:
  - Added `tests/test_auth_rbac.py` and updated `tests/test_api_workflow.py` and `tests/test_voting_workflow.py` for authenticated requests.

### 2026-12-05 — Containerized Deployment (Dockerfile & Full Compose Stack)
- Added `Dockerfile`, `docker-entrypoint.sh`, and `.dockerignore` for building and running the FastAPI service with `uv` and automatic `alembic upgrade head` on startup.
- Updated `docker-compose.yml` to orchestrate both `postgres` (PostgreSQL 16) and `api` services with health checks and configurable environment variables (`POSTGRES_*`, `API_PORT`, `DOCKER_DATABASE_URL`, `CORS_ORIGINS`).
- Updated `.env.example` and `README.md` with cross-machine deployment and containerized JSONL import instructions.

### 2026-12-05 — Blind A/B Candidate Annotation Voting & Winner Integration
- **Database Schema (`0002_add_candidate_voting.py`)**:
  - Added `annotation_candidates` table (`source_sentence_id`, `source_name`, `csi_items`, `metadata_json`, `vote_count`) with unique constraint on `(source_sentence_id, source_name)`.
  - Added `candidate_votes` table (`source_sentence_id`, `voter_id`, `choice` [`candidate` | `tie` | `neither`], `candidate_id`, `comment`) with unique constraint on `(source_sentence_id, voter_id)` and consistency check constraint.
  - Added `voting_status` (`not_applicable`, `pending`, `tied`, `resolved`) and `winning_candidate_id` FK to `source_sentences`.
- **Import & CLI Tooling**:
  - Added `POST /api/v1/projects/{project_id}/candidates/import` and `POST /api/v1/projects/{project_id}/candidates/import-jsonl` supporting JSONL records (`id`/`external_id`, `original_text`/`text`, `csi_items` including nullable `start`/`end` offsets), optional `create_missing_categories`, and `auto_resolve_identical`.
  - Added `scripts/import_candidates.py` for direct CLI loading of paired JSONL files (such as `csi_gemma4_31b_results.jsonl` and `csi_qwen36_results.jsonl`).
- **Blind Voting & Winner Resolution**:
  - Added `GET /api/v1/projects/{project_id}/voting/next` and `GET /api/v1/sentences/{sentence_id}/voting` with deterministic per-`(sentence_id, voter_id)` randomized ordering and blinded `source_name` / `vote_count`.
  - Added `POST /api/v1/sentences/{sentence_id}/votes` (upserts voter choice and auto-resolves winner by highest vote count with configurable `min_votes`), `GET /api/v1/sentences/{sentence_id}/voting/results`, `POST /api/v1/sentences/{sentence_id}/voting/resolve` (reviewer/admin manual tie-break), `GET /api/v1/projects/{project_id}/voting/stats`, and `GET /api/v1/projects/{project_id}/voting/export`.
- **Later-Stage Pipeline Integration**:
  - Extended `SourceSentenceRead` with `voting_status`, `winning_candidate_id`, and `winning_candidate` (`id`, `source_name`, `csi_items`, `vote_count`).
  - Added `voted_only` and `voting_status` query filters to `GET /api/v1/projects/{project_id}/sentences` and `GET /api/v1/projects/{project_id}/sentences/next`.
  - Included `winning_source` in adaptation dataset exports (`GET /api/v1/projects/{project_id}/export`).
- **Tests**:
  - Added `tests/test_voting_workflow.py` covering candidate import, blind A/B voting, tie resolution, downstream adaptation/export integration, and real JSONL sample parsing.

### 2026-12-03 — Initial Backend Release
- **Database Schema (`0001_initial_schema.py`)**:
  - Created core tables: `users`, `projects`, `csi_categories`, `source_sentences`, `adaptation_submissions`, and `csi_annotations`.
- **Core API & Validation**:
  - Implemented CRUD and workflow routers for users, projects/categories, source sentences (including `/sentences/bulk` and `/sentences/next`), adaptation submissions/reviews, granular CSI span annotations, and JSON/JSONL dataset export.
  - Added span offset, auto-slicing, and project-scoped category validation in `app/services/validation.py` along with `tests/test_api_workflow.py` and `tests/test_validation.py`.
