import json
from pathlib import Path

from httpx import AsyncClient


async def _bootstrap_admin(client: AsyncClient) -> tuple[dict, dict[str, str]]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "voting_admin",
            "email": "voting_admin@example.org",
            "display_name": "Voting Admin",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    return data["user"], {"Authorization": f"Bearer {data['access_token']}"}


async def _create_user(
    client: AsyncClient,
    admin_headers: dict[str, str],
    username: str,
    role: str = "annotator",
) -> tuple[dict, dict[str, str]]:
    resp = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": username,
            "email": f"{username}@example.org",
            "display_name": username.title(),
            "password": "Password123!",
            "role": role,
        },
    )
    assert resp.status_code == 201
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"username_or_email": username, "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    return resp.json(), {"Authorization": f"Bearer {login_resp.json()['access_token']}"}


async def _create_project(
    client: AsyncClient,
    admin_headers: dict[str, str],
    name: str = "Voting Project",
) -> dict:
    resp = await client.post(
        "/api/v1/projects",
        headers=admin_headers,
        json={
            "name": name,
            "language_code": "en",
            "source_culture": "American",
        },
    )
    assert resp.status_code == 201
    return resp.json()


async def test_candidate_import_blind_voting_and_later_stage_pipeline(
    client: AsyncClient,
) -> None:
    _admin, admin_headers = await _bootstrap_admin(client)
    voter_1, v1_headers = await _create_user(client, admin_headers, "voter_1", role="annotator")
    voter_2, v2_headers = await _create_user(client, admin_headers, "voter_2", role="annotator")
    voter_3, v3_headers = await _create_user(client, admin_headers, "voter_3", role="annotator")
    reviewer, rev_headers = await _create_user(client, admin_headers, "rev_1", role="reviewer")
    project = await _create_project(client, admin_headers, "US-to-IN CSI Voting")

    gemma_records = [
        {
            "id": "rocstories_train_41769",
            "split": "train",
            "index": 41769,
            "source": "mintujupally/ROCStories",
            "domain": "rocstories",
            "original_text": (
                "Ethan's baseball team was going to a tournament. "
                "The tournament was in Kansas City."
            ),
            "csi_items": [
                {"item": "Kansas City", "category": "places", "start": 71, "end": 82},
            ],
        },
        {
            "id": "rocstories_train_35933",
            "split": "train",
            "index": 35933,
            "original_text": "Ralph decided he wanted fresh turkey for Thanksgiving dinner.",
            "csi_items": [
                {"item": "turkey", "category": "food", "start": 30, "end": 36},
                {"item": "Thanksgiving", "category": "festivals", "start": 41, "end": 53},
            ],
        },
    ]
    qwen_jsonl = "\n".join(
        [
            json.dumps(
                {
                    "id": "rocstories_train_41769",
                    "split": "train",
                    "index": 41769,
                    "original_text": (
                        "Ethan's baseball team was going to a tournament. "
                        "The tournament was in Kansas City."
                    ),
                    "csi_items": [
                        {"item": "baseball", "category": "games", "start": 8, "end": 16},
                        {"item": "Kansas City", "category": "places", "start": 71, "end": 82},
                    ],
                }
            ),
            json.dumps(
                {
                    "id": "rocstories_train_35933",
                    "split": "train",
                    "index": 35933,
                    "original_text": "Ralph decided he wanted fresh turkey for Thanksgiving dinner.",
                    "csi_items": [
                        {"item": "Thanksgiving", "category": "festivals", "start": None, "end": None},
                    ],
                }
            ),
        ]
    )

    imp_gemma = await client.post(
        f"/api/v1/projects/{project['id']}/candidates/import",
        headers=admin_headers,
        json={
            "source_name": "gemma4_31b",
            "records": gemma_records,
            "create_missing_categories": True,
        },
    )
    assert imp_gemma.status_code == 201
    assert imp_gemma.json() == {
        "source_name": "gemma4_31b",
        "sentences_created": 2,
        "sentences_matched": 0,
        "candidates_created": 2,
        "candidates_updated": 0,
        "categories_created": 3,
        "auto_resolved_sentences": 0,
    }

    imp_qwen = await client.post(
        f"/api/v1/projects/{project['id']}/candidates/import-jsonl",
        headers=admin_headers,
        json={
            "source_name": "qwen36",
            "jsonl_content": qwen_jsonl,
            "create_missing_categories": True,
        },
    )
    assert imp_qwen.status_code == 201
    assert imp_qwen.json()["sentences_created"] == 0
    assert imp_qwen.json()["sentences_matched"] == 2
    assert imp_qwen.json()["candidates_created"] == 2
    assert imp_qwen.json()["categories_created"] == 1  # 'games' added

    # Before voting, voted_only=true adaptation queue is empty
    adapt_before = await client.get(
        f"/api/v1/projects/{project['id']}/sentences/next",
        headers=v1_headers,
        params={
            "annotator_id": voter_1["id"],
            "target_culture": "Indian",
            "voted_only": "true",
        },
    )
    assert adapt_before.status_code == 200
    assert adapt_before.json() is None

    # Fetch first blind voting prompt for voter_1
    prompt_1 = await client.get(
        f"/api/v1/projects/{project['id']}/voting/next",
        headers=v1_headers,
        params={"voter_id": voter_1["id"]},
    )
    assert prompt_1.status_code == 200
    p1 = prompt_1.json()
    assert p1["external_id"] == "rocstories_train_41769"
    assert p1["blind"] is True
    assert p1["voting_status"] == "pending"
    assert [c["label"] for c in p1["candidates"]] == ["Option A", "Option B"]
    assert all(c["source_name"] is None for c in p1["candidates"])
    assert all(c["vote_count"] is None for c in p1["candidates"])

    # Same voter refreshing the prompt sees the exact same deterministic order
    prompt_1_repeat = await client.get(
        f"/api/v1/sentences/{p1['source_sentence_id']}/voting",
        headers=v1_headers,
        params={"voter_id": voter_1["id"]},
    )
    assert prompt_1_repeat.status_code == 200
    assert [c["candidate_id"] for c in prompt_1_repeat.json()["candidates"]] == [
        c["candidate_id"] for c in p1["candidates"]
    ]

    # Identify candidate IDs by csi_items length (qwen has 2 items, gemma has 1)
    qwen_cand_id = next(
        c["candidate_id"] for c in p1["candidates"] if len(c["csi_items"]) == 2
    )
    gemma_cand_id = next(
        c["candidate_id"] for c in p1["candidates"] if len(c["csi_items"]) == 1
    )

    # Voter 1 votes for gemma -> resolves immediately (1 vs 0)
    v1_resp = await client.post(
        f"/api/v1/sentences/{p1['source_sentence_id']}/votes",
        headers=v1_headers,
        json={"voter_id": voter_1["id"], "choice": "candidate", "candidate_id": gemma_cand_id},
    )
    assert v1_resp.status_code == 200
    assert v1_resp.json()["voting_status"] == "resolved"
    assert v1_resp.json()["winning_candidate_id"] == gemma_cand_id
    assert v1_resp.json()["winning_source_name"] == "gemma4_31b"

    # Voter 2 votes for qwen -> tie (1 vs 1)
    v2_resp = await client.post(
        f"/api/v1/sentences/{p1['source_sentence_id']}/votes",
        headers=v2_headers,
        json={"voter_id": voter_2["id"], "choice": "candidate", "candidate_id": qwen_cand_id},
    )
    assert v2_resp.status_code == 200
    assert v2_resp.json()["voting_status"] == "tied"
    assert v2_resp.json()["winning_candidate_id"] is None

    # Voter 3 breaks the tie in favor of qwen (1 vs 2)
    v3_resp = await client.post(
        f"/api/v1/sentences/{p1['source_sentence_id']}/votes",
        headers=v3_headers,
        json={
            "voter_id": voter_3["id"],
            "choice": "candidate",
            "candidate_id": qwen_cand_id,
            "comment": "Captures baseball and Monster Bash/Kansas City better.",
        },
    )
    assert v3_resp.status_code == 200
    res3 = v3_resp.json()
    assert res3["voting_status"] == "resolved"
    assert res3["winning_candidate_id"] == qwen_cand_id
    assert res3["winning_source_name"] == "qwen36"
    assert res3["total_votes"] == 3

    # Voter 1's voting queue advances to the second sentence
    prompt_2 = await client.get(
        f"/api/v1/projects/{project['id']}/voting/next",
        headers=v1_headers,
        params={"voter_id": voter_1["id"]},
    )
    assert prompt_2.status_code == 200
    p2 = prompt_2.json()
    assert p2["external_id"] == "rocstories_train_35933"

    # Voter 1 votes 'tie' on sentence 2, then reviewer manually resolves it
    tie_resp = await client.post(
        f"/api/v1/sentences/{p2['source_sentence_id']}/votes",
        headers=v1_headers,
        json={"voter_id": voter_1["id"], "choice": "tie"},
    )
    assert tie_resp.status_code == 200
    assert tie_resp.json()["voting_status"] == "tied"
    assert tie_resp.json()["tie_votes"] == 1

    # Annotator cannot manually resolve
    forbidden_resolve = await client.post(
        f"/api/v1/sentences/{p2['source_sentence_id']}/voting/resolve",
        headers=v1_headers,
        json={
            "resolved_by_id": voter_1["id"],
            "winning_candidate_id": p2["candidates"][0]["candidate_id"],
        },
    )
    assert forbidden_resolve.status_code == 403

    # Reviewer resolves sentence 2
    p2_gemma_id = next(
        c["candidate_id"] for c in p2["candidates"] if len(c["csi_items"]) == 2
    )
    manual_resolve = await client.post(
        f"/api/v1/sentences/{p2['source_sentence_id']}/voting/resolve",
        headers=rev_headers,
        json={
            "resolved_by_id": reviewer["id"],
            "winning_candidate_id": p2_gemma_id,
        },
    )
    assert manual_resolve.status_code == 200
    assert manual_resolve.json()["voting_status"] == "resolved"
    assert manual_resolve.json()["winning_source_name"] == "gemma4_31b"

    # Voter 1 voting queue is now exhausted
    prompt_done = await client.get(
        f"/api/v1/projects/{project['id']}/voting/next",
        headers=v1_headers,
        params={"voter_id": voter_1["id"]},
    )
    assert prompt_done.status_code == 200
    assert prompt_done.json() is None

    # Project voting stats
    stats_resp = await client.get(
        f"/api/v1/projects/{project['id']}/voting/stats",
        headers=v1_headers,
    )
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["total_sentences_with_candidates"] == 2
    assert stats["resolved_sentences"] == 2
    assert stats["total_votes"] == 4
    assert stats["tie_votes"] == 1
    src_map = {s["source_name"]: s for s in stats["sources"]}
    assert src_map["qwen36"]["win_count"] == 1
    assert src_map["qwen36"]["total_votes"] == 2
    assert src_map["gemma4_31b"]["win_count"] == 1
    assert src_map["gemma4_31b"]["total_votes"] == 1

    # Later stage: sentences/next?voted_only=true returns winning candidate and its csi_items
    adapt_next = await client.get(
        f"/api/v1/projects/{project['id']}/sentences/next",
        headers=v1_headers,
        params={
            "annotator_id": voter_1["id"],
            "target_culture": "Indian",
            "voted_only": "true",
        },
    )
    assert adapt_next.status_code == 200
    next_sent = adapt_next.json()
    assert next_sent["id"] == p1["source_sentence_id"]
    assert next_sent["winning_candidate_id"] == qwen_cand_id
    assert next_sent["winning_candidate"]["source_name"] == "qwen36"
    assert len(next_sent["winning_candidate"]["csi_items"]) == 2

    # Export winning annotations in JSONL and JSON (reviewer/admin)
    export_jsonl = await client.get(
        f"/api/v1/projects/{project['id']}/voting/export",
        headers=rev_headers,
        params={"format": "jsonl"},
    )
    assert export_jsonl.status_code == 200
    exported_lines = [json.loads(line) for line in export_jsonl.text.strip().splitlines()]
    assert len(exported_lines) == 2
    assert exported_lines[0]["winning_source"] == "qwen36"
    assert exported_lines[1]["winning_source"] == "gemma4_31b"

    # Use winning sentence in adaptation submission and check adaptation export includes winning_source
    proj_detail = (
        await client.get(f"/api/v1/projects/{project['id']}", headers=v1_headers)
    ).json()
    cat_by_code = {c["code"]: c for c in proj_detail["csi_categories"]}
    winning_item = next_sent["winning_candidate"]["csi_items"][0]
    sub_resp = await client.post(
        "/api/v1/submissions",
        headers=v1_headers,
        json={
            "source_sentence_id": next_sent["id"],
            "annotator_id": voter_1["id"],
            "target_culture": "Indian",
            "adapted_text": (
                "Ethan's cricket team was going to a tournament. "
                "The tournament was in Mumbai."
            ),
            "submit": True,
            "csi_annotations": [
                {
                    "category_id": cat_by_code[winning_item["category"]]["id"],
                    "source_start_char": winning_item["start"],
                    "source_end_char": winning_item["end"],
                    "equivalent_csi": "cricket",
                    "adaptation_strategy": "cultural_equivalent",
                }
            ],
        },
    )
    assert sub_resp.status_code == 201

    adapt_export = await client.get(
        f"/api/v1/projects/{project['id']}/export",
        headers=rev_headers,
        params={"format": "json"},
    )
    assert adapt_export.status_code == 200
    assert adapt_export.json()[0]["winning_source"] == "qwen36"


async def test_voting_edge_cases_and_auto_resolve_identical(client: AsyncClient) -> None:
    _admin, admin_headers = await _bootstrap_admin(client)
    user_1, u1_headers = await _create_user(client, admin_headers, "edge_u1")
    user_2, u2_headers = await _create_user(client, admin_headers, "edge_u2")
    project = await _create_project(client, admin_headers, "Edge Cases Project")

    identical_item = [{"item": "diwali", "category": "festivals", "start": 10, "end": 16}]
    # Sentence 1 has identical candidates, Sentence 2 differs
    await client.post(
        f"/api/v1/projects/{project['id']}/candidates/import",
        headers=admin_headers,
        json={
            "source_name": "gemma4_31b",
            "records": [
                {"id": "s1", "original_text": "Celebrate diwali together.", "csi_items": identical_item},
                {"id": "s2", "original_text": "Drink lassi at home.", "csi_items": []},
            ],
        },
    )
    res_b = await client.post(
        f"/api/v1/projects/{project['id']}/candidates/import",
        headers=admin_headers,
        json={
            "source_name": "qwen36",
            "auto_resolve_identical": True,
            "records": [
                {"id": "s1", "original_text": "Celebrate diwali together.", "csi_items": identical_item},
                {
                    "id": "s2",
                    "original_text": "Drink lassi at home.",
                    "csi_items": [{"item": "lassi", "category": "drinks", "start": 6, "end": 11}],
                },
            ],
        },
    )
    assert res_b.status_code == 201
    assert res_b.json()["auto_resolved_sentences"] == 1

    # voting/next with unresolved_only=True skips auto-resolved s1 and returns s2
    next_vote = await client.get(
        f"/api/v1/projects/{project['id']}/voting/next",
        headers=u1_headers,
        params={"voter_id": user_1["id"]},
    )
    assert next_vote.status_code == 200
    s2_prompt = next_vote.json()
    assert s2_prompt["external_id"] == "s2"

    # min_votes=2 keeps sentence pending on first vote, resolves on second vote
    cand_id = s2_prompt["candidates"][0]["candidate_id"]
    first = await client.post(
        f"/api/v1/sentences/{s2_prompt['source_sentence_id']}/votes",
        headers=u1_headers,
        json={"voter_id": user_1["id"], "choice": "candidate", "candidate_id": cand_id, "min_votes": 2},
    )
    assert first.status_code == 200
    assert first.json()["voting_status"] == "pending"
    assert first.json()["winning_candidate_id"] is None

    # Changing user_1's vote to neither updates cleanly
    changed = await client.post(
        f"/api/v1/sentences/{s2_prompt['source_sentence_id']}/votes",
        headers=u1_headers,
        json={"voter_id": user_1["id"], "choice": "neither", "min_votes": 2},
    )
    assert changed.status_code == 200
    assert changed.json()["neither_votes"] == 1
    assert changed.json()["total_votes"] == 1

    # Invalid vote payloads return 422
    bad_tie = await client.post(
        f"/api/v1/sentences/{s2_prompt['source_sentence_id']}/votes",
        headers=u2_headers,
        json={"voter_id": user_2["id"], "choice": "tie", "candidate_id": cand_id},
    )
    assert bad_tie.status_code == 422

    # Mismatched text for same external_id returns 422
    mismatch = await client.post(
        f"/api/v1/projects/{project['id']}/candidates/import",
        headers=admin_headers,
        json={
            "source_name": "other_model",
            "records": [{"id": "s1", "original_text": "Different text!", "csi_items": []}],
        },
    )
    assert mismatch.status_code == 422


async def test_import_sample_from_actual_jsonl_files(client: AsyncClient) -> None:
    """Verify the real workspace JSONL files parse and import cleanly if present."""
    root = Path(__file__).resolve().parents[2]
    gemma_path = root / "csi_gemma4_31b_results.jsonl"
    qwen_path = root / "csi_qwen36_results.jsonl"
    if not (gemma_path.is_file() and qwen_path.is_file()):
        return

    _admin, admin_headers = await _bootstrap_admin(client)
    project = await _create_project(client, admin_headers, "Real JSONL Sample")
    gemma_lines = gemma_path.read_text(encoding="utf-8").splitlines()
    qwen_lines = qwen_path.read_text(encoding="utf-8").splitlines()
    # Include first 5 lines plus line 1325 (rocstories_train_35933 with null offsets)
    sample_indices = [0, 1, 2, 3, 4, 1324]
    gemma_sample = "\n".join(gemma_lines[i] for i in sample_indices)
    qwen_sample = "\n".join(qwen_lines[i] for i in sample_indices)

    r1 = await client.post(
        f"/api/v1/projects/{project['id']}/candidates/import-jsonl",
        headers=admin_headers,
        json={
            "source_name": "gemma4_31b",
            "jsonl_content": gemma_sample,
            "create_missing_categories": True,
        },
    )
    assert r1.status_code == 201
    assert r1.json()["sentences_created"] == 6

    r2 = await client.post(
        f"/api/v1/projects/{project['id']}/candidates/import-jsonl",
        headers=admin_headers,
        json={
            "source_name": "qwen36",
            "jsonl_content": qwen_sample,
            "create_missing_categories": True,
        },
    )
    assert r2.status_code == 201
    assert r2.json()["sentences_matched"] == 6
    assert r2.json()["candidates_created"] == 6

    # Verify voting and deleting a sentence with winning_candidate_id works cleanly
    voter, voter_headers = await _create_user(client, admin_headers, "real_voter")
    prompt = (
        await client.get(
            f"/api/v1/projects/{project['id']}/voting/next",
            headers=voter_headers,
            params={"voter_id": voter["id"]},
        )
    ).json()
    vote_resp = await client.post(
        f"/api/v1/sentences/{prompt['source_sentence_id']}/votes",
        headers=voter_headers,
        json={
            "voter_id": voter["id"],
            "choice": "candidate",
            "candidate_id": prompt["candidates"][0]["candidate_id"],
        },
    )
    assert vote_resp.status_code == 200
    assert vote_resp.json()["winning_candidate_id"] is not None

    del_resp = await client.delete(
        f"/api/v1/sentences/{prompt['source_sentence_id']}",
        headers=admin_headers,
    )
    assert del_resp.status_code == 204
