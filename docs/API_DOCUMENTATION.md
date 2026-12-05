# CSI Cross-Cultural Annotation Backend — API Documentation

Complete HTTP API reference for the **CSI Cross-Cultural Annotation API** (`v0.1.0`).

- **Base URL (local):** `http://localhost:8000`
- **API v1 Prefix:** `/api/v1`
- **Interactive Docs:** `GET /docs` (Swagger UI) and `GET /redoc` (ReDoc)
- **Content Type:** `application/json` (except streaming JSONL exports which return `application/x-ndjson`)
- **CORS Allowed Origins (default):** `http://localhost:3000`, `http://localhost:5173`

---

## Table of Contents

1. [Conventions, Pagination & Errors](#1-conventions-pagination--errors)
2. [Authentication & Role-Based Permissions](#2-authentication--role-based-permissions)
3. [Enums Reference](#3-enums-reference)
4. [Health Check](#4-health-check)
5. [Users](#5-users)
6. [Projects & CSI Categories](#6-projects--csi-categories)
7. [Source Sentences](#7-source-sentences)
8. [Candidate Annotation Import & Blind A/B Voting](#8-candidate-annotation-import--blind-ab-voting)
9. [Adaptation Submissions & Review](#9-adaptation-submissions--review)
10. [Granular CSI Span Annotations](#10-granular-csi-span-annotations)
11. [Dataset Exports](#11-dataset-exports)

---

## 1. Conventions, Pagination & Errors

### Pagination

List endpoints (`GET /users`, `GET /projects`, `GET /projects/{id}/sentences`, `GET /submissions`) accept query parameters:

| Parameter | Type | Default | Constraints |
| --- | --- | --- | --- |
| `limit` | integer | `50` | `1 <= limit <= 200` |
| `offset` | integer | `0` | `offset >= 0` |

Response envelope (`PaginatedResponse[T]`):

```json
{
  "items": [],
  "total": 0,
  "limit": 50,
  "offset": 0
}
```

### Error Responses

Standard FastAPI JSON error payload:

```json
{
  "detail": "Human-readable explanation of the error."
}
```

Common HTTP status codes:

| Code | Meaning | Typical Causes |
| --- | --- | --- |
| `401` | Unauthorized | Missing, invalid, or expired `Authorization: Bearer <token>` header, or wrong login/current password |
| `403` | Forbidden | Inactive account, insufficient role (`admin`/`reviewer`), attempting to act on another user's resource without `admin`, or `annotator` passing `blind=false` |
| `404` | Not Found | Referenced user, project, category, sentence, submission, or annotation UUID does not exist |
| `409` | Conflict | Duplicate username/email/project/category/submission, deleting a referenced category, reviewing a `draft` submission, reverting an `approved` submission to `draft`, or voting on a sentence with `< 2` candidates |
| `422` | Unprocessable Entity | Pydantic validation error, out-of-bounds character offsets, `source_span_text` mismatch, `submit=true` without `adapted_text`, category belonging to another project, invalid vote choice/candidate combination, or text mismatch on `external_id` during candidate import |

---

## 2. Authentication & Role-Based Permissions

All `/api/v1/*` endpoints require `Authorization: Bearer <access_token>` except `POST /api/v1/auth/register` and `POST /api/v1/auth/login` (`GET /health` is also public).

### `POST /api/v1/auth/register`

Self-register a new user (`201 Created`). The **first user** registered in an empty database is automatically assigned role `"admin"`; all subsequent self-registrations receive `"annotator"`.

**Request Body:**
```json
{
  "username": "ananya_in",
  "email": "ananya@example.org",
  "display_name": "Ananya",
  "password": "StrongPassword123!",
  "cultural_background": "Indian"
}
```
- `password`: 8–128 chars.

**Response (`201 Created`):**
```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "user": {
    "id": "b63f5a98-9f5c-414b-9e6a-0c7a5f6f9c12",
    "username": "ananya_in",
    "email": "ananya@example.org",
    "display_name": "Ananya",
    "role": "annotator",
    "cultural_background": "Indian",
    "is_active": true,
    "created_at": "2026-12-05T10:00:00Z",
    "updated_at": "2026-12-05T10:00:00Z"
  }
}
```

### `POST /api/v1/auth/login`

Authenticate using `username_or_email` (aliases `username` and `email` also accepted) and `password` (`200 OK`, returns `AuthResponse`). Inactive users receive `403 Forbidden`.

### `GET /api/v1/auth/me`

Return the currently authenticated `UserRead` (`200 OK`).

### `POST /api/v1/auth/change-password`

Update the current user's password (`204 No Content`). Body: `{ "current_password": "...", "new_password": "..." }`.

### Role Matrix

- **`admin`**: Full access (create users & change roles/active status, create/edit/delete projects, categories, sentences, import candidates, plus all reviewer and annotator capabilities).
- **`reviewer`**: List/inspect users, view unblinded `/voting/results`, manually resolve voting ties (`/voting/resolve`), list/inspect/review all submissions (`/submissions/{id}/review`), export datasets (`/voting/export`, `/export`), plus vote and submit adaptations.
- **`annotator`**: View projects/categories/sentences/voting stats, vote blindly (`/voting/next`, `/votes`), fetch adaptation queue (`/sentences/next`), and create/view/edit/delete only their **own** submissions & CSI spans. Note: optional acting-user fields (`annotator_id`, `voter_id`, `reviewed_by_id`, `resolved_by_id`) default to the authenticated user's ID and cannot be set to another user unless the caller is `admin`.

---

## 3. Enums Reference

| Enum | Values |
| --- | --- |
| `UserRole` | `"admin"`, `"reviewer"`, `"annotator"` |
| `SentenceStatus` | `"pending"`, `"in_progress"`, `"completed"`, `"archived"` |
| `VotingStatus` | `"not_applicable"`, `"pending"`, `"tied"`, `"resolved"` |
| `VoteChoice` | `"candidate"`, `"tie"`, `"neither"` |
| `SubmissionStatus` | `"draft"`, `"submitted"`, `"approved"`, `"needs_revision"` |
| `AdaptationStrategy` | `"cultural_equivalent"`, `"substitution"`, `"generalization"`, `"explicitation"`, `"retention"`, `"omission"` |

---

## 4. Health Check

### `GET /health`

Verifies API availability and database connectivity (`SELECT 1`).

**Response (`200 OK`):**
```json
{
  "status": "ok",
  "database": "ok"
}
```

**Response (`503 Service Unavailable`):**
```json
{
  "status": "degraded",
  "database": "unreachable"
}
```

---

## 5. Users

### `POST /api/v1/users`

Create a new annotator, reviewer, or admin user (`201 Created`, **`admin` only**).

**Request Body:**
```json
{
  "username": "ananya_in",
  "email": "ananya@example.org",
  "display_name": "Ananya",
  "password": "StrongPassword123!",
  "role": "annotator",
  "cultural_background": "Indian"
}
```
- `username`: 2–64 chars, matches `^[a-zA-Z0-9_.-]+$` (unique)
- `email`: 5–255 chars (unique)
- `display_name`: 1–120 chars
- `password`: 8–128 chars (stored as bcrypt hash; never returned in responses)
- `role`: `UserRole` (default `"annotator"`)
- `cultural_background`: optional string (max 100)

**Response (`201 Created`):**
```json
{
  "id": "b63f5a98-9f5c-414b-9e6a-0c7a5f6f9c12",
  "username": "ananya_in",
  "email": "ananya@example.org",
  "display_name": "Ananya",
  "role": "annotator",
  "cultural_background": "Indian",
  "is_active": true,
  "created_at": "2026-12-05T10:00:00Z",
  "updated_at": "2026-12-05T10:00:00Z"
}
```

### `GET /api/v1/users`

List users (`200 OK`).

**Query Parameters:** `role` (`UserRole`), `is_active` (`bool`), `limit`, `offset`.

### `GET /api/v1/users/{user_id}`

Retrieve a single user by UUID (`200 OK`).

### `PATCH /api/v1/users/{user_id}`

Update mutable fields (`display_name`, `role`, `cultural_background`, `is_active`) (`200 OK`).

---

## 6. Projects & CSI Categories

### `POST /api/v1/projects`

Create a project and optional initial CSI category taxonomy in one transaction (`201 Created`).

**Request Body:**
```json
{
  "name": "EN US-to-IN Adaptation",
  "description": "Cross-cultural adaptation from American to Indian English",
  "language_code": "en",
  "source_culture": "American",
  "created_by_id": "b63f5a98-9f5c-414b-9e6a-0c7a5f6f9c12",
  "csi_categories": [
    {
      "name": "Food & Drink",
      "code": "food",
      "description": "Dishes, beverages, and culinary traditions",
      "color_hex": "#3B82F6",
      "display_order": 1
    }
  ]
}
```
- `code`: 1–64 chars, matches `^[a-z0-9_.-]+$`
- `color_hex`: `#RRGGBB` (default `"#3B82F6"`)

**Response (`201 Created`):** `ProjectDetailRead` (includes `csi_categories` array).

### `GET /api/v1/projects`

List projects (`200 OK`, paginated `ProjectRead`).

### `GET /api/v1/projects/{project_id}`

Retrieve project details including `csi_categories` (`200 OK`, `ProjectDetailRead`).

### `PATCH /api/v1/projects/{project_id}`

Update project `name`, `description`, `language_code`, or `source_culture` (`200 OK`).

### `DELETE /api/v1/projects/{project_id}`

Delete a project and all cascaded categories, sentences, candidates, votes, and submissions (`204 No Content`).

### `POST /api/v1/projects/{project_id}/categories`

Add a CSI category to an existing project (`201 Created`).

### `GET /api/v1/projects/{project_id}/categories`

List CSI categories for a project ordered by `(display_order, name)` (`200 OK`).

### `PATCH /api/v1/projects/{project_id}/categories/{category_id}`

Update a CSI category (`200 OK`).

### `DELETE /api/v1/projects/{project_id}/categories/{category_id}`

Delete a CSI category (`204 No Content`). Returns `409 Conflict` if referenced by any `CSIAnnotation`.

---

## 7. Source Sentences

### `POST /api/v1/projects/{project_id}/sentences`

Create a single source sentence (`201 Created`).

**Request Body:**
```json
{
  "external_id": "ex-001",
  "text": "We ate pumpkin pie during Thanksgiving while watching football.",
  "source_culture": "American",
  "metadata_json": { "domain": "daily" }
}
```

**Response (`201 Created` — `SourceSentenceRead`):**
```json
{
  "id": "e1d8e0b2-8c7b-4f92-a2c0-74c45c1b0c41",
  "project_id": "55c92b0c-456d-40f6-9b5a-112233445566",
  "external_id": "ex-001",
  "text": "We ate pumpkin pie during Thanksgiving while watching football.",
  "source_culture": "American",
  "metadata_json": { "domain": "daily" },
  "status": "pending",
  "voting_status": "not_applicable",
  "winning_candidate_id": null,
  "winning_candidate": null,
  "created_at": "2026-12-05T10:05:00Z",
  "updated_at": "2026-12-05T10:05:00Z"
}
```

### `POST /api/v1/projects/{project_id}/sentences/bulk`

Bulk import 1 to 5,000 sentences (`201 Created`).

**Request Body:**
```json
{
  "sentences": [
    { "external_id": "ex-001", "text": "..." },
    { "external_id": "ex-002", "text": "..." }
  ]
}
```

### `GET /api/v1/projects/{project_id}/sentences`

List sentences in a project (`200 OK`, paginated `SourceSentenceRead`).

**Query Parameters:**

| Parameter | Type | Description |
| --- | --- | --- |
| `status` | `SentenceStatus` | Filter by adaptation status |
| `voting_status` | `VotingStatus` | Filter by voting resolution status |
| `voted_only` | `bool` | If `true`, only return sentences with a `winning_candidate_id` |
| `source_culture` | `string` | Filter by `source_culture` |
| `search` | `string` | Case-insensitive substring match against `text` or `external_id` |
| `limit`, `offset` | `int` | Pagination bounds |

### `GET /api/v1/projects/{project_id}/sentences/next`

Return the earliest non-archived sentence in import order that does not yet have an `AdaptationSubmission` for `(annotator_id, target_culture)` (`200 OK`, returns `SourceSentenceRead | null`).

**Query Parameters:**

| Parameter | Required | Type | Description |
| --- | --- | --- | --- |
| `annotator_id` | Yes | `uuid` | Annotator user UUID |
| `target_culture` | Yes | `string` | Target culture (1–100 chars) |
| `voted_only` | No | `bool` (default `false`) | Only return sentences with a resolved `winning_candidate_id` |
| `voting_status` | No | `VotingStatus` | Filter by voting status (e.g. `"resolved"`) |

When a sentence has a winning candidate from Stage 1 voting, `winning_candidate` is populated:
```json
"winning_candidate": {
  "id": "3c7b2f8e-1a5d-4d62-9b1c-998877665544",
  "source_name": "qwen36",
  "csi_items": [
    { "item": "baseball", "category": "games", "start": 8, "end": 16 }
  ],
  "vote_count": 2
}
```

### `GET /api/v1/sentences/{sentence_id}`

Retrieve a single `SourceSentenceRead` (`200 OK`).

### `PATCH /api/v1/sentences/{sentence_id}`

Update `external_id`, `text`, `source_culture`, `metadata_json`, or `status` (`200 OK`).

### `DELETE /api/v1/sentences/{sentence_id}`

Delete a sentence and all associated candidates, votes, and submissions (`204 No Content`).

---

## 8. Candidate Annotation Import & Blind A/B Voting

### `POST /api/v1/projects/{project_id}/candidates/import`

Import a JSON batch (1–5,000 records) of candidate CSI annotations for a named source/model (`201 Created`). Matches existing project sentences by `external_id` (or exact `text` if `external_id` is omitted) and creates missing sentences automatically.

**Request Body:**
```json
{
  "source_name": "gemma4_31b",
  "create_missing_categories": true,
  "auto_resolve_identical": false,
  "records": [
    {
      "id": "rocstories_train_41769",
      "split": "train",
      "index": 41769,
      "source": "mintujupally/ROCStories",
      "domain": "rocstories",
      "original_text": "Ethan's baseball team was going to a tournament. The tournament was in Kansas City.",
      "csi_items": [
        { "item": "Kansas City", "category": "places", "start": 71, "end": 82 }
      ]
    }
  ]
}
```
- Accepts `id` or `external_id`, and `original_text` or `text`.
- `csi_items[].start` and `end` may both be integers (`0 <= start < end <= len(text)`) or both `null`.
- `create_missing_categories`: auto-creates project `CSICategory` rows for any unseen `csi_items[].category` codes.
- `auto_resolve_identical`: if `true`, sentences whose candidates all share identical `csi_items` are marked `voting_status = "resolved"` automatically.

**Response (`201 Created`):**
```json
{
  "source_name": "gemma4_31b",
  "sentences_created": 1500,
  "sentences_matched": 0,
  "candidates_created": 1500,
  "candidates_updated": 0,
  "categories_created": 17,
  "auto_resolved_sentences": 0
}
```

### `POST /api/v1/projects/{project_id}/candidates/import-jsonl`

Same import semantics as above, accepting raw newline-delimited JSONL text (`201 Created`).

**Request Body:**
```json
{
  "source_name": "qwen36",
  "jsonl_content": "{\"id\": \"...\", \"original_text\": \"...\", \"csi_items\": [...]}\n...",
  "create_missing_categories": true,
  "auto_resolve_identical": false
}
```

### `GET /api/v1/projects/{project_id}/voting/next`

Fetch the next non-archived sentence with `>= 2` candidates that `voter_id` has not voted on yet (`200 OK`, returns `SentenceVotingPrompt | null`).

**Query Parameters:**

| Parameter | Required | Type | Default | Description |
| --- | --- | --- | --- | --- |
| `voter_id` | Yes | `uuid` | — | Voter user UUID |
| `unresolved_only` | No | `bool` | `true` | Only serve `pending`/`tied` sentences |
| `include_tied` | No | `bool` | `true` | Include `tied` sentences in queue |
| `blind` | No | `bool` | `true` | Hide `source_name`/`vote_count` and deterministically shuffle order per `(sentence_id, voter_id)` |

**Response (`200 OK` — `SentenceVotingPrompt`):**
```json
{
  "source_sentence_id": "e1d8e0b2-8c7b-4f92-a2c0-74c45c1b0c41",
  "project_id": "55c92b0c-456d-40f6-9b5a-112233445566",
  "external_id": "rocstories_train_41769",
  "text": "Ethan's baseball team was going to a tournament. The tournament was in Kansas City.",
  "source_culture": "American",
  "metadata_json": { "split": "train", "index": 41769, "domain": "rocstories" },
  "voting_status": "pending",
  "winning_candidate_id": null,
  "blind": true,
  "candidates": [
    {
      "candidate_id": "11111111-1111-1111-1111-111111111111",
      "label": "Option A",
      "source_name": null,
      "csi_items": [
        { "item": "baseball", "category": "games", "start": 8, "end": 16 },
        { "item": "Kansas City", "category": "places", "start": 71, "end": 82 }
      ],
      "vote_count": null
    },
    {
      "candidate_id": "22222222-2222-2222-2222-222222222222",
      "label": "Option B",
      "source_name": null,
      "csi_items": [
        { "item": "Kansas City", "category": "places", "start": 71, "end": 82 }
      ],
      "vote_count": null
    }
  ],
  "existing_vote": null
}
```

### `GET /api/v1/sentences/{sentence_id}/voting`

Fetch the voting prompt for a specific sentence (`200 OK`, `SentenceVotingPrompt`).

**Query Parameters:** `voter_id` (optional `uuid`; populates `existing_vote` if voter already voted), `blind` (`bool`, default `true`).

### `POST /api/v1/sentences/{sentence_id}/votes`

Cast or update a user's vote (`200 OK`, `SentenceVotingResults`). Automatically recalculates candidate `vote_count`s and resolves `winning_candidate_id` / `voting_status`.

**Request Body:**
```json
{
  "voter_id": "b63f5a98-9f5c-414b-9e6a-0c7a5f6f9c12",
  "choice": "candidate",
  "candidate_id": "11111111-1111-1111-1111-111111111111",
  "comment": "Captures both sports and location CSIs.",
  "min_votes": 1
}
```
- `choice: "candidate"` requires non-null `candidate_id` belonging to this sentence.
- `choice: "tie"` or `"neither"` requires `candidate_id: null`.
- `min_votes`: minimum votes required on the top leader before `voting_status` transitions to `"resolved"` (default `1`).

**Response (`200 OK` — `SentenceVotingResults`):**
```json
{
  "source_sentence_id": "e1d8e0b2-8c7b-4f92-a2c0-74c45c1b0c41",
  "external_id": "rocstories_train_41769",
  "text": "Ethan's baseball team was going to a tournament. The tournament was in Kansas City.",
  "voting_status": "resolved",
  "winning_candidate_id": "11111111-1111-1111-1111-111111111111",
  "winning_source_name": "qwen36",
  "total_votes": 1,
  "tie_votes": 0,
  "neither_votes": 0,
  "candidates": [
    {
      "candidate_id": "22222222-2222-2222-2222-222222222222",
      "source_name": "gemma4_31b",
      "csi_items": [{ "item": "Kansas City", "category": "places", "start": 71, "end": 82 }],
      "vote_count": 0,
      "is_winner": false
    },
    {
      "candidate_id": "11111111-1111-1111-1111-111111111111",
      "source_name": "qwen36",
      "csi_items": [
        { "item": "baseball", "category": "games", "start": 8, "end": 16 },
        { "item": "Kansas City", "category": "places", "start": 71, "end": 82 }
      ],
      "vote_count": 1,
      "is_winner": true
    }
  ],
  "votes": [
    {
      "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
      "source_sentence_id": "e1d8e0b2-8c7b-4f92-a2c0-74c45c1b0c41",
      "voter_id": "b63f5a98-9f5c-414b-9e6a-0c7a5f6f9c12",
      "choice": "candidate",
      "candidate_id": "11111111-1111-1111-1111-111111111111",
      "comment": "Captures both sports and location CSIs.",
      "created_at": "2026-12-05T10:15:00Z",
      "updated_at": "2026-12-05T10:15:00Z"
    }
  ]
}
```

### `GET /api/v1/sentences/{sentence_id}/voting/results`

Retrieve unblinded `SentenceVotingResults` for a sentence (`200 OK`).

### `POST /api/v1/sentences/{sentence_id}/voting/resolve`

Manually select or override the winning candidate (`200 OK`, `SentenceVotingResults`). Restricted to `reviewer` or `admin` users (`403` otherwise).

**Request Body:**
```json
{
  "resolved_by_id": "reviewer-uuid",
  "winning_candidate_id": "11111111-1111-1111-1111-111111111111"
}
```

### `GET /api/v1/projects/{project_id}/voting/stats`

Return project-wide voting progress and per-source statistics (`200 OK`).

**Response (`200 OK`):**
```json
{
  "project_id": "55c92b0c-456d-40f6-9b5a-112233445566",
  "total_sentences_with_candidates": 1500,
  "pending_sentences": 1200,
  "tied_sentences": 50,
  "resolved_sentences": 250,
  "total_votes": 380,
  "tie_votes": 30,
  "neither_votes": 10,
  "sources": [
    { "source_name": "gemma4_31b", "candidate_count": 1500, "total_votes": 150, "win_count": 105 },
    { "source_name": "qwen36", "candidate_count": 1500, "total_votes": 190, "win_count": 145 }
  ]
}
```

---

## 9. Adaptation Submissions & Review

### `POST /api/v1/submissions`

Create a cultural adaptation submission (`201 Created`). Enforces at most one submission per `(source_sentence_id, annotator_id, target_culture)` (`409` on duplicate). Creating the first submission on a `pending` sentence transitions the sentence `status` to `"in_progress"`.

**Request Body:**
```json
{
  "source_sentence_id": "e1d8e0b2-8c7b-4f92-a2c0-74c45c1b0c41",
  "annotator_id": "b63f5a98-9f5c-414b-9e6a-0c7a5f6f9c12",
  "target_culture": "Indian",
  "adapted_text": "Ethan's cricket team was going to a tournament. The tournament was in Mumbai.",
  "notes": "Localized sport and city.",
  "submit": true,
  "csi_annotations": [
    {
      "category_id": "cat-uuid",
      "source_start_char": 8,
      "source_end_char": 16,
      "source_span_text": "baseball",
      "equivalent_csi": "cricket",
      "target_start_char": 8,
      "target_end_char": 15,
      "adaptation_strategy": "cultural_equivalent",
      "explanation": "Cricket is the culturally salient team sport."
    }
  ]
}
```
- `source_span_text` is optional; if omitted it is sliced from `source_sentence.text[source_start_char:source_end_char]`, and if provided it must match (`422` otherwise).
- `target_start_char` and `target_end_char` must both be set or both be `null`.
- `submit: true` requires non-blank `adapted_text`.

### `GET /api/v1/submissions`

List submissions (`200 OK`, paginated `AdaptationSubmissionRead`).

**Query Parameters:** `project_id`, `source_sentence_id`, `annotator_id`, `target_culture`, `status` (`SubmissionStatus`), `limit`, `offset`.

### `GET /api/v1/submissions/{submission_id}`

Retrieve a submission with `csi_annotations` (`200 OK`).

### `PATCH /api/v1/submissions/{submission_id}`

Update `adapted_text`, `notes`, `submit` (`true` -> `"submitted"`, `false` -> `"draft"` unless already `"approved"` which returns `409`), or atomically replace `csi_annotations` (`200 OK`).

### `POST /api/v1/submissions/{submission_id}/review`

Approve or request revision on a non-draft submission (`200 OK`). Restricted to `reviewer` or `admin` users (`403` otherwise); rejects `draft` submissions with `409`.

**Request Body:**
```json
{
  "status": "approved",
  "reviewed_by_id": "reviewer-uuid",
  "review_comment": "Natural adaptation."
}
```

### `DELETE /api/v1/submissions/{submission_id}`

Delete a submission and its CSI annotations (`204 No Content`).

---

## 10. Granular CSI Span Annotations

### `POST /api/v1/submissions/{submission_id}/annotations`

Append a single `CSIAnnotationInput` span to an existing submission (`201 Created`, `CSIAnnotationRead`).

### `PATCH /api/v1/submissions/{submission_id}/annotations/{annotation_id}`

Partially update any field on a single CSI annotation (`200 OK`, `CSIAnnotationRead`). Re-slices `source_span_text` automatically if source offsets change and `source_span_text` is omitted.

### `DELETE /api/v1/submissions/{submission_id}/annotations/{annotation_id}`

Remove a single CSI annotation (`204 No Content`).

---

## 11. Dataset Exports

### `GET /api/v1/projects/{project_id}/voting/export`

Export winning candidate CSI annotations from Stage 1 voting (`200 OK`).

**Query Parameters:**
- `format`: `"jsonl"` (default, streaming `application/x-ndjson`, filename `project_{project_id}_winning_csi.jsonl`) or `"json"` (`JSONResponse` array)
- `resolved_only`: `bool` (default `true`; if `false`, includes unresolved sentences that have candidates)

**Record Shape:**
```json
{
  "id": "rocstories_train_41769",
  "source_sentence_id": "e1d8e0b2-8c7b-4f92-a2c0-74c45c1b0c41",
  "external_id": "rocstories_train_41769",
  "original_text": "Ethan's baseball team was going to a tournament. The tournament was in Kansas City.",
  "source_culture": "American",
  "voting_status": "resolved",
  "winning_candidate_id": "11111111-1111-1111-1111-111111111111",
  "winning_source": "qwen36",
  "winning_vote_count": 2,
  "total_votes": 3,
  "tie_votes": 0,
  "neither_votes": 0,
  "csi_items": [
    { "item": "baseball", "category": "games", "start": 8, "end": 16 },
    { "item": "Kansas City", "category": "places", "start": 71, "end": 82 }
  ],
  "metadata": { "split": "train", "index": 41769, "domain": "rocstories" }
}
```

### `GET /api/v1/projects/{project_id}/export`

Export Stage 2 cultural adaptation submissions (`200 OK`).

**Query Parameters:**
- `format`: `"jsonl"` (default, streaming `application/x-ndjson`, filename `project_{project_id}_adaptations.jsonl`) or `"json"` (`JSONResponse` array)
- `target_culture`: optional filter
- `status`: optional `SubmissionStatus` filter

**Record Shape:**
```json
{
  "submission_id": "...",
  "project_id": "...",
  "project_name": "EN US-to-IN Adaptation",
  "language_code": "en",
  "source_sentence_id": "...",
  "external_id": "rocstories_train_41769",
  "source_culture": "American",
  "target_culture": "Indian",
  "source_text": "...",
  "adapted_text": "...",
  "submission_status": "approved",
  "notes": null,
  "metadata": {},
  "winning_source": "qwen36",
  "submitted_at": "2026-12-05T10:30:00+00:00",
  "annotator": {
    "id": "...",
    "username": "ananya_in",
    "cultural_background": "Indian"
  },
  "csi_annotations": [
    {
      "id": "...",
      "category_code": "games",
      "category_name": "Games",
      "source_start_char": 8,
      "source_end_char": 16,
      "source_span_text": "baseball",
      "equivalent_csi": "cricket",
      "target_start_char": 8,
      "target_end_char": 15,
      "adaptation_strategy": "cultural_equivalent",
      "explanation": "Cricket is the culturally salient team sport."
    }
  ]
}
```
