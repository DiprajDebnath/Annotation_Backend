# CSI Cross-Cultural Annotation Backend — System Documentation

## 1. Overview

The **CSI Cross-Cultural Annotation Backend** is a REST API service built for curating an **intra-lingual cross-cultural text adaptation** dataset.

In a project, source sentences containing **Culture-Specific Items (CSIs)** are imported and queued for annotators targeting a specific culture. For each source sentence and target culture, an annotator:

1. Identifies one or more CSI character spans in the source sentence and tags each with a project-configured CSI category.
2. Supplies the equivalent CSI in the target cultural context, optionally aligning character offsets in the adapted sentence and recording an adaptation strategy and explanation.
3. Writes the adapted sentence containing the cultural equivalents and submits it for review.
4. Reviewers or administrators inspect submitted adaptations (`approved` or `needs_revision`), and approved or filtered records are exported as JSON or streaming JSONL.

---

## 2. Technology Stack & Runtime Configuration

| Component | Technology / Version Constraint | Purpose |
| --- | --- | --- |
| Language | Python `>=3.11` | Async backend runtime |
| Web Framework | FastAPI (`>=0.115.0`) + Uvicorn (`>=0.32.0`) | HTTP routing, OpenAPI docs, dependency injection |
| Validation / Settings | Pydantic (`>=2.9.0`), `pydantic-settings` (`>=2.6.0`) | Request/response schemas and `.env` configuration |
| ORM & DB Driver | SQLAlchemy 2.0 async (`>=2.0.36`), `asyncpg` (`>=0.30.0`), `psycopg[binary]` (`>=3.2.0`) | Async database engine, sessions, and PostgreSQL drivers |
| Migrations | Alembic (`>=1.14.0`) | Async schema migrations (`alembic/env.py`) |
| Database (Production) | PostgreSQL 16 (`postgres:16-alpine` in `docker-compose.yml`) | Primary relational store |
| Test & Lint Tooling | `pytest` (`>=8.3.0`), `pytest-asyncio` (`>=0.24.0`), `httpx` (`>=0.27.0`), `aiosqlite` (`>=0.20.0`), `ruff` (`>=0.7.0`) | In-memory async HTTP/DB tests and linting |

### Configuration (`app/core/config.py`)

Settings are loaded from environment variables or `.env` via `Settings(BaseSettings)` and cached with `@lru_cache` (`get_settings()`):

| Variable | Default | Description |
| --- | --- | --- |
| `APP_NAME` | `"CSI Cross-Cultural Annotation API"` | FastAPI application title |
| `APP_ENV` | `"development"` | Environment label |
| `DEBUG` | `False` | FastAPI debug flag |
| `API_V1_PREFIX` | `"/api/v1"` | URL prefix for all v1 API routers |
| `DATABASE_URL` | `"postgresql+asyncpg://postgres:postgres@localhost:5432/csi_annotation"` | Async SQLAlchemy database URL |
| `DB_ECHO` | `False` | Enable SQLAlchemy SQL logging |
| `DB_POOL_SIZE` | `10` | SQLAlchemy connection pool size |
| `DB_MAX_OVERFLOW` | `20` | SQLAlchemy max overflow connections |
| `CORS_ORIGINS` | `["http://localhost:3000", "http://localhost:5173"]` | Allowed CORS origins |

`docker-compose.yml` provisions a local PostgreSQL 16 container (`csi_annotation_postgres`) on port `5432` with database `csi_annotation`, user `postgres`, password `postgres`, persistent volume `postgres_data`, and a `pg_isready` health check.

---

## 3. Architecture & Module Layout

The codebase follows a layered FastAPI structure separating HTTP transport, validation services, Pydantic schemas, ORM models, and database session/migration plumbing.

```mermaid
flowchart LR
    Client["HTTP Client / Frontend"] --> Main["app/main.py (FastAPI + CORS + /health)"]
    Main --> Router["app/api/v1/__init__.py (/api/v1)"]
    Router --> Users["users.py"]
    Router --> Projects["projects.py"]
    Router --> Sentences["sentences.py"]
    Router --> Submissions["submissions.py"]
    Router --> Export["export.py"]

    Users & Projects & Sentences & Submissions & Export --> Deps["app/api/deps.py (get_or_404, get_pagination)"]
    Submissions --> Validation["app/services/validation.py (span & category checks)"]
    Users & Projects & Sentences & Submissions & Export --> Schemas["app/schemas/*.py (Pydantic v2)"]
    Users & Projects & Sentences & Submissions & Export & Validation --> Models["app/models/*.py (SQLAlchemy 2.0 ORM)"]
    Models --> DB["app/db/session.py (AsyncSessionLocal / get_db)"]
    DB --> PG[("PostgreSQL 16")]
```

### Module Inventory

- `app/main.py` — `create_app()` factory configuring FastAPI, `CORSMiddleware`, `/health` DB probe (`SELECT 1`), and mounting `api_v1_router` under `settings.API_V1_PREFIX`.
- `app/core/config.py` — `Settings` and `get_settings()`.
- `app/db/base.py` — `Base(DeclarativeBase)` with deterministic `NAMING_CONVENTION`, `UUIDPrimaryKeyMixin` (UUIDv4 PK), and `TimestampMixin` (`created_at`, `updated_at` timezone-aware timestamps).
- `app/db/session.py` — Async engine (`pool_pre_ping=True`), `AsyncSessionLocal` (`expire_on_commit=False`, `autoflush=False`), and `get_db()` per-request session dependency with rollback on exception.
- `app/models/` — Domain ORM entities (`user.py`, `project.py`, `annotation.py`, exported in `__init__.py`).
- `app/schemas/` — Pydantic v2 request/response schemas (`common.py`, `user.py`, `project.py`, `sentence.py`, `submission.py`).
- `app/services/validation.py` — Domain validation for source spans, optional target spans, and project-scoped CSI category membership.
- `app/api/deps.py` — Shared `PaginationParams` (`limit` 1–200, default 50; `offset >= 0`) and `get_or_404()` helper.
- `app/api/v1/` — Resource routers (`users.py`, `projects.py`, `sentences.py`, `submissions.py`, `export.py`).
- `alembic/` — Async Alembic environment (`env.py`) and initial migration (`versions/0001_initial_schema.py`).

---

## 4. Data Model & Database Schema

### Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ projects : "created_by_id (SET NULL)"
    users ||--o{ adaptation_submissions : "annotator_id (RESTRICT)"
    users ||--o{ adaptation_submissions : "reviewed_by_id (SET NULL)"
    projects ||--o{ csi_categories : "project_id (CASCADE)"
    projects ||--o{ source_sentences : "project_id (CASCADE)"
    source_sentences ||--o{ adaptation_submissions : "source_sentence_id (CASCADE)"
    adaptation_submissions ||--o{ csi_annotations : "submission_id (CASCADE)"
    csi_categories ||--o{ csi_annotations : "category_id (RESTRICT)"

    users {
        uuid id PK
        string username UK
        string email UK
        string display_name
        enum role
        string cultural_background
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    projects {
        uuid id PK
        string name UK
        text description
        string language_code
        string source_culture
        uuid created_by_id FK
        timestamptz created_at
        timestamptz updated_at
    }

    csi_categories {
        uuid id PK
        uuid project_id FK
        string name
        string code
        text description
        string color_hex
        int display_order
        timestamptz created_at
        timestamptz updated_at
    }

    source_sentences {
        uuid id PK
        uuid project_id FK
        string external_id
        text text
        string source_culture
        jsonb metadata_json
        enum status
        timestamptz created_at
        timestamptz updated_at
    }

    adaptation_submissions {
        uuid id PK
        uuid source_sentence_id FK
        uuid annotator_id FK
        string target_culture
        text adapted_text
        text notes
        enum status
        uuid reviewed_by_id FK
        text review_comment
        timestamptz submitted_at
        timestamptz created_at
        timestamptz updated_at
    }

    csi_annotations {
        uuid id PK
        uuid submission_id FK
        uuid category_id FK
        int source_start_char
        int source_end_char
        text source_span_text
        text equivalent_csi
        int target_start_char
        int target_end_char
        enum adaptation_strategy
        text explanation
        timestamptz created_at
        timestamptz updated_at
    }
```

### Enums (`native_enum=False` with CHECK constraints)

- **`UserRole`** (`user_role`): `admin`, `reviewer`, `annotator`
- **`SentenceStatus`** (`sentence_status`): `pending`, `in_progress`, `completed`, `archived`
- **`SubmissionStatus`** (`submission_status`): `draft`, `submitted`, `approved`, `needs_revision`
- **`AdaptationStrategy`** (`adaptation_strategy`): `cultural_equivalent`, `substitution`, `generalization`, `explicitation`, `retention`, `omission`

### Key Constraints & Indexes

- **`users`**: Unique indexes on `username` and `email`.
- **`projects`**: Unique constraint on `name`; `created_by_id` FK (`ON DELETE SET NULL`).
- **`csi_categories`**: `uq_csi_categories_project_name` (`project_id`, `name`) and `uq_csi_categories_project_code` (`project_id`, `code`); `project_id` indexed (`ON DELETE CASCADE`).
- **`source_sentences`**: `metadata_json` is PostgreSQL `JSONB` (`server_default='{}'::jsonb`); indexes on `project_id`, `external_id`, `status`.
- **`adaptation_submissions`**: `uq_submission_sentence_annotator_culture` (`source_sentence_id`, `annotator_id`, `target_culture`) ensures at most one submission per `(sentence, annotator, target_culture)`; `annotator_id` uses `ON DELETE RESTRICT`; `source_sentence_id` uses `ON DELETE CASCADE`; indexes on `source_sentence_id`, `annotator_id`, `target_culture`, `status`.
- **`csi_annotations`**:
  - `source_start_char >= 0`
  - `source_end_char > source_start_char`
  - `(target_start_char IS NULL AND target_end_char IS NULL) OR (target_start_char >= 0 AND target_end_char > target_start_char)`
  - `category_id` uses `ON DELETE RESTRICT`; `submission_id` uses `ON DELETE CASCADE`.

---

## 5. Core Workflows & Business Logic

### 5.1 Project & CSI Category Management

- Projects can be created together with an initial list of `csi_categories` in a single atomic transaction (`POST /api/v1/projects`), or categories can be added/edited/removed later.
- Category `code` must match `^[a-z0-9_.-]+$`, and `color_hex` defaults to `#3B82F6` (`^#[0-9A-Fa-f]{6}$`).
- Deleting a category (`DELETE /api/v1/projects/{id}/categories/{category_id}`) checks `CSIAnnotation` references first and returns `409 Conflict` if any annotation references it.

### 5.2 Sentence Import & Annotation Queue

- `POST /api/v1/projects/{id}/sentences/bulk` imports 1 to 5,000 sentences per call.
- Both single and bulk sentence creation assign explicit UTC timestamps (`base_time + timedelta(microseconds=idx)` for bulk batches) so `GET /sentences` and `GET /sentences/next` deterministically preserve import order.
- `GET /api/v1/projects/{id}/sentences/next?annotator_id=...&target_culture=...` returns the earliest non-archived `SourceSentence` in the project that does not yet have an `AdaptationSubmission` for `(annotator_id, target_culture)` (or `null` if the queue is exhausted).

### 5.3 Submission & Review State Machine

```mermaid
stateDiagram-v2
    [*] --> draft: "POST /submissions (submit=false)"
    [*] --> submitted: "POST /submissions (submit=true, adapted_text non-empty)"
    draft --> submitted: "PATCH /submissions/{id} (submit=true)"
    submitted --> draft: "PATCH /submissions/{id} (submit=false)"
    submitted --> approved: "POST /submissions/{id}/review (reviewer/admin)"
    submitted --> needs_revision: "POST /submissions/{id}/review (reviewer/admin)"
    needs_revision --> submitted: "PATCH /submissions/{id} (submit=true)"
    needs_revision --> draft: "PATCH /submissions/{id} (submit=false)"
    approved --> approved: "Re-review allowed by reviewer/admin"
```

Key rules enforced in `app/api/v1/submissions.py` and `app/schemas/submission.py`:

- Creating the first submission on a `pending` `SourceSentence` transitions that sentence's status to `in_progress`.
- Submitting (`submit=true`) requires non-blank `adapted_text` (`422` otherwise).
- Reviewing (`POST /submissions/{id}/review`) rejects `draft` submissions with `409 Conflict` and restricts `reviewed_by_id` to users with role `reviewer` or `admin` (`403 Forbidden` otherwise).
- Reverting an `approved` submission back to `draft` (`submit=false`) is rejected with `409 Conflict`.

### 5.4 Span & Category Validation (`app/services/validation.py`)

Every CSI annotation created or updated undergoes `validate_csi_annotations()`:

1. **Project scoping**: All `category_id`s must belong to the parent `SourceSentence.project_id` (`422` otherwise).
2. **Source span validation & auto-slicing**:
   - Verifies `0 <= source_start_char < source_end_char <= len(source_text)`.
   - Slices `source_text[source_start_char:source_end_char]`. If the caller omits `source_span_text`, it is populated automatically; if provided and mismatched, `422` is raised.
   - On `PATCH /submissions/{id}/annotations/{annotation_id}`, if `source_start_char` or `source_end_char` changes and `source_span_text` is omitted, `source_span_text` is re-sliced automatically.
3. **Target span validation**:
   - `target_start_char` and `target_end_char` must either both be `null` or both be set.
   - If set, `adapted_text` must be non-null and `0 <= target_start_char < target_end_char <= len(adapted_text)` (`422` otherwise).
   - Updating `adapted_text` on `PATCH /submissions/{id}` without replacing `csi_annotations` re-validates all existing target spans against the new `adapted_text`.

### 5.5 Dataset Export (`app/api/v1/export.py`)

`GET /api/v1/projects/{project_id}/export` filters submissions by `project_id`, optional `target_culture`, and optional `status`, eagerly loading `source_sentence`, `annotator`, and `csi_annotations.category`.

- `format=jsonl` (default): returns a `StreamingResponse` (`application/x-ndjson`, `Content-Disposition: attachment; filename="project_{project_id}_adaptations.jsonl"`).
- `format=json`: returns a `JSONResponse` array.

Each exported record includes:

```json
{
  "submission_id": "...",
  "project_id": "...",
  "project_name": "...",
  "language_code": "en",
  "source_sentence_id": "...",
  "external_id": "ex-001",
  "source_culture": "American",
  "target_culture": "Indian",
  "source_text": "...",
  "adapted_text": "...",
  "submission_status": "approved",
  "notes": null,
  "metadata": {},
  "submitted_at": "2026-12-04T08:00:00+00:00",
  "annotator": {
    "id": "...",
    "username": "...",
    "cultural_background": "Indian"
  },
  "csi_annotations": [
    {
      "id": "...",
      "category_code": "food",
      "category_name": "Food & Drink",
      "source_start_char": 7,
      "source_end_char": 18,
      "source_span_text": "pumpkin pie",
      "equivalent_csi": "gajar ka halwa",
      "target_start_char": 7,
      "target_end_char": 21,
      "adaptation_strategy": "cultural_equivalent",
      "explanation": null
    }
  ]
}
```

---

## 6. API Endpoint Reference

| Resource | Method & Path | Query Params | Success Code |
| --- | --- | --- | --- |
| Health | `GET /health` | — | `200` (`503` if DB unreachable) |
| Users | `POST /api/v1/users` | — | `201` |
| Users | `GET /api/v1/users` | `role`, `is_active`, `limit`, `offset` | `200` |
| Users | `GET /api/v1/users/{user_id}` | — | `200` |
| Users | `PATCH /api/v1/users/{user_id}` | — | `200` |
| Projects | `POST /api/v1/projects` | — | `201` |
| Projects | `GET /api/v1/projects` | `limit`, `offset` | `200` |
| Projects | `GET /api/v1/projects/{project_id}` | — | `200` |
| Projects | `PATCH /api/v1/projects/{project_id}` | — | `200` |
| Projects | `DELETE /api/v1/projects/{project_id}` | — | `204` |
| Categories | `POST /api/v1/projects/{project_id}/categories` | — | `201` |
| Categories | `GET /api/v1/projects/{project_id}/categories` | — | `200` |
| Categories | `PATCH /api/v1/projects/{project_id}/categories/{category_id}` | — | `200` |
| Categories | `DELETE /api/v1/projects/{project_id}/categories/{category_id}` | — | `204` |
| Sentences | `POST /api/v1/projects/{project_id}/sentences` | — | `201` |
| Sentences | `POST /api/v1/projects/{project_id}/sentences/bulk` | — | `201` |
| Sentences | `GET /api/v1/projects/{project_id}/sentences` | `status`, `source_culture`, `search`, `limit`, `offset` | `200` |
| Sentences | `GET /api/v1/projects/{project_id}/sentences/next` | `annotator_id` (req), `target_culture` (req) | `200` |
| Sentences | `GET /api/v1/sentences/{sentence_id}` | — | `200` |
| Sentences | `PATCH /api/v1/sentences/{sentence_id}` | — | `200` |
| Sentences | `DELETE /api/v1/sentences/{sentence_id}` | — | `204` |
| Submissions | `POST /api/v1/submissions` | — | `201` |
| Submissions | `GET /api/v1/submissions` | `project_id`, `source_sentence_id`, `annotator_id`, `target_culture`, `status`, `limit`, `offset` | `200` |
| Submissions | `GET /api/v1/submissions/{submission_id}` | — | `200` |
| Submissions | `PATCH /api/v1/submissions/{submission_id}` | — | `200` |
| Submissions | `POST /api/v1/submissions/{submission_id}/review` | — | `200` |
| Submissions | `DELETE /api/v1/submissions/{submission_id}` | — | `204` |
| CSI Spans | `POST /api/v1/submissions/{submission_id}/annotations` | — | `201` |
| CSI Spans | `PATCH /api/v1/submissions/{submission_id}/annotations/{annotation_id}` | — | `200` |
| CSI Spans | `DELETE /api/v1/submissions/{submission_id}/annotations/{annotation_id}` | — | `204` |
| Export | `GET /api/v1/projects/{project_id}/export` | `format` (`jsonl`\|`json`), `target_culture`, `status` | `200` |

---

## 7. Migrations, Testing & Quality Checks

### Alembic Migrations

- `alembic/env.py` reads `settings.DATABASE_URL`, imports `app.models` so `Base.metadata` is complete, and executes migrations asynchronously via `async_engine_from_config` + `connection.run_sync(do_run_migrations)`.
- `alembic/versions/0001_initial_schema.py` creates all 6 tables, constraints, and indexes, with a full `downgrade()`.

### Test Suite (`tests/`)

- `tests/conftest.py` provides an isolated in-memory SQLite (`sqlite+aiosqlite:///:memory:`) database per test using `StaticPool` and `PRAGMA foreign_keys=ON`.
- PostgreSQL-specific column types/defaults (`PG_UUID`, `JSONB`, `'{}'::jsonb`) are adapted to SQLite via SQLAlchemy `@compiles` hooks.
- Each HTTP request made through the `client` (`httpx.AsyncClient` + `ASGITransport`) receives a fresh `AsyncSession` from `session_factory` to mirror production `get_db` behavior.
- `tests/test_validation.py` tests span validation helpers and Pydantic schema validators.
- `tests/test_api_workflow.py` tests `/health`, full end-to-end annotation/review/export workflows, validation/conflict/permission errors, CRUD filters, revision cycles, and atomic span replacement.

Commands:

```bash
cd Annotation_Backend
.venv/bin/pytest -v
.venv/bin/ruff check .
.venv/bin/alembic upgrade head --sql
```

---

## 8. Current Scope Boundaries & Future Extensions

The current implementation intentionally leaves the following concerns for subsequent iterations:

1. **Authentication & Authorization Middleware**: Endpoints currently accept explicit `annotator_id` / `reviewed_by_id` / `created_by_id` UUIDs in request bodies/queries rather than extracting an authenticated identity from JWT/session tokens.
2. **Concurrent Queue Locking**: `GET /projects/{id}/sentences/next` does not place a temporary lease/lock on returned sentences; concurrent annotators working on the exact same `(annotator_id, target_culture)` are not prevented from fetching the same sentence simultaneously.
3. **Analytics & Inter-Annotator Agreement (IAA)**: Summary counts per project/culture and multi-annotator span/category agreement metrics are not yet implemented.
