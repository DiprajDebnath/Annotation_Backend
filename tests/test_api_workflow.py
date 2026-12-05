import json
import uuid

from httpx import AsyncClient


async def test_health_endpoint(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "ok"}


async def test_full_csi_annotation_and_export_workflow(client: AsyncClient) -> None:
    # 0. Bootstrap initial admin
    admin_reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "username": "boot_admin",
                "email": "boot_admin@example.org",
                "display_name": "Admin",
                "password": "Password123!",
            },
        )
    ).json()
    admin_headers = {"Authorization": f"Bearer {admin_reg['access_token']}"}

    # 1. Create annotator and reviewer users
    annotator_resp = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "ananya_in",
            "email": "ananya@example.org",
            "display_name": "Ananya",
            "password": "Password123!",
            "role": "annotator",
            "cultural_background": "Indian",
        },
    )
    assert annotator_resp.status_code == 201
    annotator = annotator_resp.json()
    ann_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"username_or_email": "ananya_in", "password": "Password123!"},
        )
    ).json()
    ann_headers = {"Authorization": f"Bearer {ann_login['access_token']}"}

    # Duplicate username/email returns 409
    dup_user_resp = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "ananya_in",
            "email": "other@example.org",
            "display_name": "Duplicate",
            "password": "Password123!",
        },
    )
    assert dup_user_resp.status_code == 409

    reviewer_resp = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "reviewer_1",
            "email": "reviewer@example.org",
            "display_name": "Dr. Rao",
            "password": "Password123!",
            "role": "reviewer",
        },
    )
    assert reviewer_resp.status_code == 201
    reviewer = reviewer_resp.json()
    rev_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"username_or_email": "reviewer_1", "password": "Password123!"},
        )
    ).json()
    rev_headers = {"Authorization": f"Bearer {rev_login['access_token']}"}

    # 2. Create project with initial CSI categories (admin)
    project_resp = await client.post(
        "/api/v1/projects",
        headers=admin_headers,
        json={
            "name": "EN US-to-IN Adaptation",
            "language_code": "en",
            "source_culture": "American",
            "created_by_id": reviewer["id"],
            "csi_categories": [
                {"name": "Festivals & Holidays", "code": "festival", "display_order": 1},
                {"name": "Food & Drink", "code": "food", "display_order": 2},
            ],
        },
    )
    assert project_resp.status_code == 201
    project = project_resp.json()
    cat_by_code = {c["code"]: c for c in project["csi_categories"]}

    # Add another category separately (admin)
    idiom_resp = await client.post(
        f"/api/v1/projects/{project['id']}/categories",
        headers=admin_headers,
        json={"name": "Sports & Games", "code": "sports", "display_order": 3},
    )
    assert idiom_resp.status_code == 201
    sports_cat = idiom_resp.json()

    # 3. Bulk import source sentences (admin)
    s1_text = "We ate pumpkin pie during Thanksgiving while watching football."
    s2_text = "She brought a bagel and cream cheese to the office."
    bulk_resp = await client.post(
        f"/api/v1/projects/{project['id']}/sentences/bulk",
        headers=admin_headers,
        json={
            "sentences": [
                {"external_id": "ex-001", "text": s1_text, "metadata_json": {"domain": "daily"}},
                {"external_id": "ex-002", "text": s2_text},
            ]
        },
    )
    assert bulk_resp.status_code == 201
    sentences = bulk_resp.json()
    assert len(sentences) == 2

    # Queue returns first unannotated sentence for annotator
    next_resp = await client.get(
        f"/api/v1/projects/{project['id']}/sentences/next",
        headers=ann_headers,
        params={"annotator_id": annotator["id"], "target_culture": "Indian"},
    )
    assert next_resp.status_code == 200
    assert next_resp.json()["id"] == sentences[0]["id"]

    # 4. Create draft submission with CSI spans (auto-slicing source_span_text)
    pie_start = s1_text.index("pumpkin pie")
    pie_end = pie_start + len("pumpkin pie")
    tg_start = s1_text.index("Thanksgiving")
    tg_end = tg_start + len("Thanksgiving")

    adapted_v1 = "We ate gajar ka halwa during Diwali while watching cricket."
    halwa_start = adapted_v1.index("gajar ka halwa")
    halwa_end = halwa_start + len("gajar ka halwa")

    sub_resp = await client.post(
        "/api/v1/submissions",
        headers=ann_headers,
        json={
            "source_sentence_id": sentences[0]["id"],
            "annotator_id": annotator["id"],
            "target_culture": "Indian",
            "adapted_text": adapted_v1,
            "submit": False,
            "csi_annotations": [
                {
                    "category_id": cat_by_code["food"]["id"],
                    "source_start_char": pie_start,
                    "source_end_char": pie_end,
                    "equivalent_csi": "gajar ka halwa",
                    "target_start_char": halwa_start,
                    "target_end_char": halwa_end,
                    "adaptation_strategy": "cultural_equivalent",
                },
                {
                    "category_id": cat_by_code["festival"]["id"],
                    "source_start_char": tg_start,
                    "source_end_char": tg_end,
                    "equivalent_csi": "Diwali",
                    "adaptation_strategy": "substitution",
                },
            ],
        },
    )
    assert sub_resp.status_code == 201
    submission = sub_resp.json()
    assert submission["status"] == "draft"
    assert submission["csi_annotations"][0]["source_span_text"] == "pumpkin pie"
    assert submission["csi_annotations"][1]["source_span_text"] == "Thanksgiving"

    # Deleting a category currently referenced by an annotation returns 409
    del_cat_resp = await client.delete(
        f"/api/v1/projects/{project['id']}/categories/{cat_by_code['food']['id']}",
        headers=admin_headers,
    )
    assert del_cat_resp.status_code == 409

    # Queue now advances to sentence 2
    next_resp_2 = await client.get(
        f"/api/v1/projects/{project['id']}/sentences/next",
        headers=ann_headers,
        params={"annotator_id": annotator["id"], "target_culture": "Indian"},
    )
    assert next_resp_2.status_code == 200
    assert next_resp_2.json()["id"] == sentences[1]["id"]

    # 5. Add a granular CSI annotation, then patch it
    fb_start = s1_text.index("football")
    fb_end = fb_start + len("football")
    add_ann_resp = await client.post(
        f"/api/v1/submissions/{submission['id']}/annotations",
        headers=ann_headers,
        json={
            "category_id": sports_cat["id"],
            "source_start_char": fb_start,
            "source_end_char": fb_end,
            "equivalent_csi": "cricket",
            "adaptation_strategy": "cultural_equivalent",
        },
    )
    assert add_ann_resp.status_code == 201
    cricket_ann = add_ann_resp.json()

    patch_ann_resp = await client.patch(
        f"/api/v1/submissions/{submission['id']}/annotations/{cricket_ann['id']}",
        headers=ann_headers,
        json={"explanation": "Replaced American football with cricket for Indian cultural salience."},
    )
    assert patch_ann_resp.status_code == 200
    assert "Indian cultural salience" in patch_ann_resp.json()["explanation"]

    # Cannot review a draft submission
    early_review = await client.post(
        f"/api/v1/submissions/{submission['id']}/review",
        headers=rev_headers,
        json={"status": "approved", "reviewed_by_id": reviewer["id"]},
    )
    assert early_review.status_code == 409

    # Submit the adaptation
    submit_resp = await client.patch(
        f"/api/v1/submissions/{submission['id']}",
        headers=ann_headers,
        json={"submit": True},
    )
    assert submit_resp.status_code == 200
    assert submit_resp.json()["status"] == "submitted"
    assert submit_resp.json()["submitted_at"] is not None

    # Annotator cannot review
    forbidden_review = await client.post(
        f"/api/v1/submissions/{submission['id']}/review",
        headers=ann_headers,
        json={"status": "approved", "reviewed_by_id": annotator["id"]},
    )
    assert forbidden_review.status_code == 403

    # Reviewer approves submission
    approve_resp = await client.post(
        f"/api/v1/submissions/{submission['id']}/review",
        headers=rev_headers,
        json={
            "status": "approved",
            "reviewed_by_id": reviewer["id"],
            "review_comment": "Natural adaptation.",
        },
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "approved"

    # Approved submission cannot be reverted to draft
    revert_resp = await client.patch(
        f"/api/v1/submissions/{submission['id']}",
        headers=ann_headers,
        json={"submit": False},
    )
    assert revert_resp.status_code == 409

    # 6. Export JSONL and JSON (reviewer/admin)
    export_jsonl = await client.get(
        f"/api/v1/projects/{project['id']}/export",
        headers=rev_headers,
        params={"format": "jsonl", "status": "approved", "target_culture": "Indian"},
    )
    assert export_jsonl.status_code == 200
    lines = [json.loads(line) for line in export_jsonl.text.strip().splitlines()]
    assert len(lines) == 1
    record = lines[0]
    assert record["source_text"] == s1_text
    assert record["adapted_text"] == adapted_v1
    assert record["target_culture"] == "Indian"
    assert len(record["csi_annotations"]) == 3
    assert {a["category_code"] for a in record["csi_annotations"]} == {
        "food",
        "festival",
        "sports",
    }

    export_json = await client.get(
        f"/api/v1/projects/{project['id']}/export",
        headers=rev_headers,
        params={"format": "json"},
    )
    assert export_json.status_code == 200
    assert len(export_json.json()) == 1


async def test_validation_errors_on_submission_creation(client: AsyncClient) -> None:
    user_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "u1",
            "email": "u1@example.org",
            "display_name": "U1",
            "password": "Password123!",
        },
    )
    user_id = user_resp.json()["user"]["id"]
    admin_headers = {"Authorization": f"Bearer {user_resp.json()['access_token']}"}

    p1 = (
        await client.post(
            "/api/v1/projects",
            headers=admin_headers,
            json={
                "name": "P1",
                "csi_categories": [{"name": "Food", "code": "food"}],
            },
        )
    ).json()
    p2 = (
        await client.post(
            "/api/v1/projects",
            headers=admin_headers,
            json={
                "name": "P2",
                "csi_categories": [{"name": "Food", "code": "food"}],
            },
        )
    ).json()

    sentence = (
        await client.post(
            f"/api/v1/projects/{p1['id']}/sentences",
            headers=admin_headers,
            json={"text": "He ordered fish and chips."},
        )
    ).json()

    # Category from another project (p2) must fail with 422
    wrong_cat_resp = await client.post(
        "/api/v1/submissions",
        headers=admin_headers,
        json={
            "source_sentence_id": sentence["id"],
            "annotator_id": user_id,
            "target_culture": "Indian",
            "adapted_text": "He ordered masala dosa.",
            "csi_annotations": [
                {
                    "category_id": p2["csi_categories"][0]["id"],
                    "source_start_char": 11,
                    "source_end_char": 25,
                    "equivalent_csi": "masala dosa",
                }
            ],
        },
    )
    assert wrong_cat_resp.status_code == 422

    # Random non-existent sentence returns 404
    missing_sentence = await client.post(
        "/api/v1/submissions",
        headers=admin_headers,
        json={
            "source_sentence_id": str(uuid.uuid4()),
            "annotator_id": user_id,
            "target_culture": "Indian",
        },
    )
    assert missing_sentence.status_code == 404


async def test_crud_filters_revision_and_atomic_replace_endpoints(client: AsyncClient) -> None:
    # Bootstrap admin first
    admin_reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "username": "rev_admin",
                "email": "rev_admin@example.org",
                "display_name": "Admin",
                "password": "Password123!",
            },
        )
    ).json()
    admin = admin_reg["user"]
    admin_headers = {"Authorization": f"Bearer {admin_reg['access_token']}"}

    # Users CRUD + filtering
    u_resp = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "maya_in",
            "email": "maya@example.org",
            "display_name": "Maya",
            "password": "Password123!",
            "role": "annotator",
        },
    )
    assert u_resp.status_code == 201
    annotator = u_resp.json()
    ann_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"username_or_email": "maya_in", "password": "Password123!"},
        )
    ).json()
    ann_headers = {"Authorization": f"Bearer {ann_login['access_token']}"}

    list_users = await client.get(
        "/api/v1/users",
        headers=admin_headers,
        params={"role": "annotator", "is_active": True},
    )
    assert list_users.status_code == 200
    assert list_users.json()["total"] == 1

    get_user = await client.get(f"/api/v1/users/{annotator['id']}", headers=ann_headers)
    assert get_user.status_code == 200
    patch_user = await client.patch(
        f"/api/v1/users/{annotator['id']}",
        headers=ann_headers,
        json={"cultural_background": "South Indian"},
    )
    assert patch_user.status_code == 200
    assert patch_user.json()["cultural_background"] == "South Indian"

    # Project & category CRUD
    proj = (
        await client.post(
            "/api/v1/projects",
            headers=admin_headers,
            json={
                "name": "Temp Project",
                "csi_categories": [
                    {"name": "Food", "code": "food", "display_order": 1},
                    {"name": "Unused", "code": "unused", "display_order": 2},
                ],
            },
        )
    ).json()
    cat_by_code = {c["code"]: c for c in proj["csi_categories"]}

    assert (await client.get("/api/v1/projects", headers=ann_headers)).json()["total"] == 1
    assert (await client.get(f"/api/v1/projects/{proj['id']}", headers=ann_headers)).status_code == 200
    patched_proj = await client.patch(
        f"/api/v1/projects/{proj['id']}",
        headers=admin_headers,
        json={"name": "CSI Project v2"},
    )
    assert patched_proj.status_code == 200
    assert patched_proj.json()["name"] == "CSI Project v2"

    cats_resp = await client.get(f"/api/v1/projects/{proj['id']}/categories", headers=ann_headers)
    assert len(cats_resp.json()) == 2
    patched_cat = await client.patch(
        f"/api/v1/projects/{proj['id']}/categories/{cat_by_code['food']['id']}",
        headers=admin_headers,
        json={"color_hex": "#10B981"},
    )
    assert patched_cat.status_code == 200
    assert patched_cat.json()["color_hex"] == "#10B981"

    # Delete unreferenced category succeeds
    del_unused = await client.delete(
        f"/api/v1/projects/{proj['id']}/categories/{cat_by_code['unused']['id']}",
        headers=admin_headers,
    )
    assert del_unused.status_code == 204

    # Sentences list, search, update, archive, next=null
    s1_text = "He drank root beer at the diner."
    s1 = (
        await client.post(
            f"/api/v1/projects/{proj['id']}/sentences",
            headers=admin_headers,
            json={"external_id": "s-1", "text": s1_text},
        )
    ).json()
    s2 = (
        await client.post(
            f"/api/v1/projects/{proj['id']}/sentences",
            headers=admin_headers,
            json={"external_id": "s-2", "text": "She wore cowboy boots."},
        )
    ).json()

    search_resp = await client.get(
        f"/api/v1/projects/{proj['id']}/sentences",
        headers=ann_headers,
        params={"search": "root beer"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] == 1

    # Archive s2 so only s1 is in queue
    patch_s2 = await client.patch(
        f"/api/v1/sentences/{s2['id']}",
        headers=admin_headers,
        json={"status": "archived"},
    )
    assert patch_s2.status_code == 200
    assert patch_s2.json()["status"] == "archived"
    assert (await client.get(f"/api/v1/sentences/{s1['id']}", headers=ann_headers)).status_code == 200

    # Create submission on s1, then queue returns null
    rb_start = s1_text.index("root beer")
    rb_end = rb_start + len("root beer")
    sub = (
        await client.post(
            "/api/v1/submissions",
            headers=ann_headers,
            json={
                "source_sentence_id": s1["id"],
                "annotator_id": annotator["id"],
                "target_culture": "Indian",
                "adapted_text": "He drank masala chai at the dhaba.",
                "submit": True,
                "csi_annotations": [
                    {
                        "category_id": cat_by_code["food"]["id"],
                        "source_start_char": rb_start,
                        "source_end_char": rb_end,
                        "equivalent_csi": "masala chai",
                    }
                ],
            },
        )
    ).json()

    empty_next = await client.get(
        f"/api/v1/projects/{proj['id']}/sentences/next",
        headers=ann_headers,
        params={"annotator_id": annotator["id"], "target_culture": "Indian"},
    )
    assert empty_next.status_code == 200
    assert empty_next.json() is None

    # Review as needs_revision, then atomically replace annotations & delete one
    rev_resp = await client.post(
        f"/api/v1/submissions/{sub['id']}/review",
        headers=admin_headers,
        json={
            "status": "needs_revision",
            "reviewed_by_id": admin["id"],
            "review_comment": "Also annotate diner.",
        },
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "needs_revision"

    diner_start = s1_text.index("diner")
    diner_end = diner_start + len("diner")
    replaced = await client.patch(
        f"/api/v1/submissions/{sub['id']}",
        headers=ann_headers,
        json={
            "csi_annotations": [
                {
                    "category_id": cat_by_code["food"]["id"],
                    "source_start_char": rb_start,
                    "source_end_char": rb_end,
                    "equivalent_csi": "masala chai",
                },
                {
                    "category_id": cat_by_code["food"]["id"],
                    "source_start_char": diner_start,
                    "source_end_char": diner_end,
                    "equivalent_csi": "dhaba",
                },
            ]
        },
    )
    assert replaced.status_code == 200
    assert len(replaced.json()["csi_annotations"]) == 2

    ann_to_del = replaced.json()["csi_annotations"][1]["id"]
    del_ann = await client.delete(
        f"/api/v1/submissions/{sub['id']}/annotations/{ann_to_del}",
        headers=ann_headers,
    )
    assert del_ann.status_code == 204
    fetched_sub = await client.get(f"/api/v1/submissions/{sub['id']}", headers=ann_headers)
    assert len(fetched_sub.json()["csi_annotations"]) == 1

    # List submissions, delete submission, delete sentence, delete project
    list_subs = await client.get(
        "/api/v1/submissions",
        headers=admin_headers,
        params={"project_id": proj["id"]},
    )
    assert list_subs.status_code == 200
    assert list_subs.json()["total"] == 1

    assert (
        await client.delete(f"/api/v1/submissions/{sub['id']}", headers=ann_headers)
    ).status_code == 204
    assert (
        await client.delete(f"/api/v1/sentences/{s2['id']}", headers=admin_headers)
    ).status_code == 204
    assert (
        await client.delete(f"/api/v1/projects/{proj['id']}", headers=admin_headers)
    ).status_code == 204
