# Frontend Incremental Build Plan

Step-by-step milestone plan for building the **CSI Cross-Cultural Annotation Frontend** from scratch against `Annotation_Backend` (see [API_DOCUMENTATION.md](API_DOCUMENTATION.md) for full request/response schemas and [SYSTEM_DOCUMENTATION.md](SYSTEM_DOCUMENTATION.md) for workflows and validation rules).

Build and test **one step at a time** against the running backend (`http://<server>:8000`) before moving to the next milestone.

---

## Step 1: Project Scaffold, API Client & Authentication

**Scope:**
- Set up app layout, routing, navigation shell, and a shared HTTP client configured via environment variable (`API_BASE_URL`, e.g., `http://localhost:8000`).
- Automatically attach `Authorization: Bearer <access_token>` to all `/api/v1/*` requests.
- Global response handling: on `401 Unauthorized`, clear stored token and redirect to `/login`; on `403 Forbidden`, show an inline permission message.
- Pages & forms:
  - **Login** (`POST /api/v1/auth/login` with `username_or_email` and `password`)
  - **Register** (`POST /api/v1/auth/register` with `username`, `email`, `display_name`, `password`, `cultural_background?`)
  - **Session restore on app startup** (`GET /api/v1/auth/me`)
  - **Profile / Change Password** (`POST /api/v1/auth/change-password`)

**How to test:**
1. Register the first user and verify it is assigned `role: "admin"`.
2. Refresh the browser and verify `/auth/me` restores the logged-in user.
3. Log out, register a second user, and verify it is assigned `role: "annotator"`.
4. Test invalid login credentials (`401`) and password change (`204`).

---

## Step 2: Users, Projects & CSI Category Taxonomy

**Scope:**
- **Users Management:**
  - `admin` only: create users with explicit `role` and `password` (`POST /api/v1/users`), update `role` / `is_active` (`PATCH /api/v1/users/{user_id}`).
  - `reviewer` / `admin`: list users (`GET /api/v1/users`).
  - Any user: edit own `display_name` and `cultural_background` (`PATCH /api/v1/users/{self_id}`).
- **Projects Dashboard:** list (`GET /api/v1/projects`), create (`POST /api/v1/projects`, `admin`), update (`PATCH /api/v1/projects/{id}`, `admin`), delete (`DELETE /api/v1/projects/{id}`, `admin`).
- **CSI Categories Manager** inside a project (`GET /api/v1/projects/{id}/categories`; `POST/PATCH/DELETE` for `admin`, including `code`, `color_hex`, and `display_order`).
- Hide admin-only actions when `user.role !== "admin"`.

**How to test:**
1. As `admin`, create a `reviewer` user and a project with initial CSI categories.
2. Log in as `annotator` and verify projects/categories are readable while create/edit/delete controls are hidden or rejected (`403`).

---

## Step 3: Sentence & Paired JSONL Candidate Import (`admin`)

**Scope:**
- **Import Panel** inside a project (`admin` only):
  - Paired JSONL candidate import (`POST /api/v1/projects/{id}/candidates/import-jsonl` or `/candidates/import`) for two model sources (e.g., `gemma4_31b` and `qwen36`), with toggles for `create_missing_categories` and `auto_resolve_identical`, displaying the returned `CandidateImportSummary`.
  - Standard sentence import (`POST /api/v1/projects/{id}/sentences` and `/sentences/bulk`).
- **Sentences Browser Table** (`GET /api/v1/projects/{id}/sentences` with `status`, `voting_status`, `voted_only`, and `search` filters).

**How to test:**
1. Upload a small sample (e.g., 10 lines) from `csi_gemma4_31b_results.jsonl` and `csi_qwen36_results.jsonl`.
2. Verify `sentences_created` on the first upload, `sentences_matched` on the second, auto-created CSI categories in the project, and `voting_status: "pending"` in the sentences table.

---

## Step 4: Stage 1 — Blind A/B Candidate Voting UI

**Scope:**
- **Voting Workspace:**
  - Fetch next unvoted sentence via `GET /api/v1/projects/{id}/voting/next` (and support revisiting a sentence via `GET /api/v1/sentences/{id}/voting`).
  - Display the source sentence for **Option A** and **Option B** (side-by-side or stacked) with color-coded CSI span highlights using project category colors.
  - Handle `csi_items` with `start: null, end: null` safely by rendering them as unanchored chips/badges without attempting string slicing on `null`.
  - Do not display `source_name` or `vote_count` before voting (both are `null` in blind mode).
- **4 Vote Actions:** `Option A` (`choice: "candidate"`), `Option B` (`choice: "candidate"`), `Tie` (`choice: "tie"`), `Neither` (`choice: "neither"`), plus optional `comment` -> `POST /api/v1/sentences/{id}/votes`.
- Show a queue-complete empty state when `/voting/next` returns `null`.

**How to test:**
1. Vote on sentences as `annotator` 1.
2. Log in as `annotator` 2 and vote oppositely on one sentence (`voting_status` becomes `"tied"`) and identically on another (`"resolved"`).
3. Verify `Option A` / `Option B` stay blind before voting and the queue advances cleanly.

---

## Step 5: Voting Dashboard, Tie-Breaking & Stage 1 Export (`reviewer` / `admin`)

**Scope:**
- **Project Voting Stats Card** (`GET /api/v1/projects/{id}/voting/stats`): show pending/tied/resolved counts and per-source win & vote totals.
- **Unblinded Results & Manual Tie-Breaker** (`GET /api/v1/sentences/{id}/voting/results` + `POST /api/v1/sentences/{id}/voting/resolve`) restricted to `reviewer` / `admin`.
- **Stage 1 Export Button** (`GET /api/v1/projects/{id}/voting/export?format=jsonl|json&resolved_only=true`).

**How to test:**
1. Log in as `reviewer`, filter sentences by `voting_status=tied`, inspect unblinded model names, and resolve a tie via `/voting/resolve`.
2. Verify stats update and download the winning CSI JSONL/JSON export.

---

## Step 6: Stage 2 — Cultural Adaptation Editor (Using Winning CSIs)

**Scope:**
- **Adaptation Queue Controls:** `target_culture` input + `voted_only` toggle calling `GET /api/v1/projects/{id}/sentences/next?target_culture=...&voted_only=true`.
- **Pre-populated Winning CSIs:** when `winning_candidate` is present on the sentence, pre-fill CSI draft items from `winning_candidate.csi_items` (matching `category` code to `CSICategory.id`) and show `winning_candidate.source_name` + `vote_count`. Require the annotator to highlight character spans if any item had `start: null, end: null`.
- **Interactive Span Highlighter:**
  - Source text character range selection (`source_start_char`, `source_end_char`)
  - Optional target text character range selection (`target_start_char`, `target_end_char` — both set or both `null`)
  - Per-CSI fields: `category_id`, `equivalent_csi` (required), `adaptation_strategy`, `explanation`
  - Adapted sentence textarea (`adapted_text`) and `notes`
- **Save Draft** (`submit: false`) and **Submit** (`submit: true`, requires non-blank `adapted_text`) via `POST /api/v1/submissions` and `PATCH /api/v1/submissions/{id}` (plus granular `/submissions/{id}/annotations` if desired).

**How to test:**
1. As `annotator`, enable `voted_only=true`, verify only resolved sentences load with winning CSIs pre-populated.
2. Save a draft (`status: "draft"`), reload/edit it, and submit (`status: "submitted"`).

---

## Step 7: Submission Review Queue & Final Dataset Export (`reviewer` / `admin`)

**Scope:**
- **Submissions List** (`GET /api/v1/submissions` — scoped to own submissions for `annotator`; all submissions with `project_id`, `target_culture`, and `status` filters for `reviewer`/`admin`).
- **Review Screen** (`POST /api/v1/submissions/{id}/review` with `approved` / `needs_revision` and `review_comment`) for `reviewer` / `admin`.
- **Annotator Revision Flow:** edit and resubmit `needs_revision` submissions.
- **Final Adaptation Export** (`GET /api/v1/projects/{id}/export?format=jsonl|json&target_culture=...&status=...`).

**How to test:**
1. Submit an adaptation as `annotator`.
2. Mark it `needs_revision` as `reviewer` with a comment.
3. Edit and resubmit as `annotator`, approve as `reviewer`, and download the final JSONL/JSON export verifying `winning_source` and `csi_annotations`.
