from datetime import timedelta

from httpx import AsyncClient

from app.core.security import create_access_token
from app.models.user import UserRole


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_registration_bootstrap_login_and_password_change(client: AsyncClient) -> None:
    # Unauthenticated request to protected endpoint returns 401
    unauth = await client.get("/api/v1/projects")
    assert unauth.status_code == 401

    # First registered user automatically becomes admin
    first = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "first_admin",
            "email": "first@example.org",
            "display_name": "First Admin",
            "password": "AdminPassword123",
        },
    )
    assert first.status_code == 201
    first_data = first.json()
    assert first_data["user"]["role"] == "admin"
    assert "password_hash" not in first_data["user"]
    admin_headers = _auth_headers(first_data["access_token"])

    # Second registered user becomes annotator
    second = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "second_annotator",
            "email": "second@example.org",
            "display_name": "Second Annotator",
            "password": "AnnotatorPassword123",
        },
    )
    assert second.status_code == 201
    second_data = second.json()
    assert second_data["user"]["role"] == "annotator"
    ann_headers = _auth_headers(second_data["access_token"])

    # /auth/me returns current user
    me_resp = await client.get("/api/v1/auth/me", headers=ann_headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["username"] == "second_annotator"

    # Change password, old password fails, new password succeeds via email or username
    bad_pw = await client.post(
        "/api/v1/auth/change-password",
        headers=ann_headers,
        json={"current_password": "wrong", "new_password": "NewPassword456"},
    )
    assert bad_pw.status_code == 401

    ok_pw = await client.post(
        "/api/v1/auth/change-password",
        headers=ann_headers,
        json={"current_password": "AnnotatorPassword123", "new_password": "NewPassword456"},
    )
    assert ok_pw.status_code == 204

    old_login = await client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "second_annotator", "password": "AnnotatorPassword123"},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "second@example.org", "password": "NewPassword456"},
    )
    assert new_login.status_code == 200
    assert new_login.json()["user"]["username"] == "second_annotator"

    # Deactivating user blocks both /auth/login and existing tokens
    deact = await client.patch(
        f"/api/v1/users/{second_data['user']['id']}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    blocked_login = await client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "second_annotator", "password": "NewPassword456"},
    )
    assert blocked_login.status_code == 403

    blocked_me = await client.get("/api/v1/auth/me", headers=ann_headers)
    assert blocked_me.status_code == 403

    # Expired token returns 401
    expired_token = create_access_token(
        first_data["user"]["id"],
        UserRole.ADMIN,
        expires_delta=timedelta(seconds=-10),
    )
    exp_resp = await client.get("/api/v1/auth/me", headers=_auth_headers(expired_token))
    assert exp_resp.status_code == 401


async def test_role_based_access_control_matrix(client: AsyncClient) -> None:
    admin_reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "username": "rbac_admin",
                "email": "rbac_admin@example.org",
                "display_name": "Admin",
                "password": "Password123!",
            },
        )
    ).json()
    admin_headers = _auth_headers(admin_reg["access_token"])

    reviewer = (
        await client.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "username": "rbac_reviewer",
                "email": "rbac_rev@example.org",
                "display_name": "Reviewer",
                "password": "Password123!",
                "role": "reviewer",
            },
        )
    ).json()
    rev_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"username_or_email": "rbac_reviewer", "password": "Password123!"},
        )
    ).json()
    rev_headers = _auth_headers(rev_login["access_token"])

    ann1_reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "username": "rbac_ann1",
                "email": "rbac_ann1@example.org",
                "display_name": "Ann 1",
                "password": "Password123!",
            },
        )
    ).json()
    ann1 = ann1_reg["user"]
    ann1_headers = _auth_headers(ann1_reg["access_token"])

    ann2_reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "username": "rbac_ann2",
                "email": "rbac_ann2@example.org",
                "display_name": "Ann 2",
                "password": "Password123!",
            },
        )
    ).json()
    ann2_headers = _auth_headers(ann2_reg["access_token"])

    # Annotator & reviewer cannot create users or projects
    assert (
        await client.post(
            "/api/v1/users",
            headers=ann1_headers,
            json={
                "username": "x",
                "email": "x@example.org",
                "display_name": "X",
                "password": "Password123!",
            },
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/projects",
            headers=rev_headers,
            json={"name": "Blocked Project"},
        )
    ).status_code == 403

    # Annotator cannot escalate own role
    assert (
        await client.patch(
            f"/api/v1/users/{ann1['id']}",
            headers=ann1_headers,
            json={"role": "admin"},
        )
    ).status_code == 403

    # Admin creates project, imports candidates
    proj = (
        await client.post(
            "/api/v1/projects",
            headers=admin_headers,
            json={
                "name": "RBAC Project",
                "csi_categories": [{"name": "Food", "code": "food"}],
            },
        )
    ).json()
    cat_id = proj["csi_categories"][0]["id"]

    # Annotator cannot import candidates
    assert (
        await client.post(
            f"/api/v1/projects/{proj['id']}/candidates/import",
            headers=ann1_headers,
            json={
                "source_name": "m1",
                "records": [{"id": "s1", "original_text": "Ate dosa.", "csi_items": []}],
            },
        )
    ).status_code == 403

    for src in ("m1", "m2"):
        imp = await client.post(
            f"/api/v1/projects/{proj['id']}/candidates/import",
            headers=admin_headers,
            json={
                "source_name": src,
                "records": [
                    {
                        "id": "s1",
                        "original_text": "We ate pumpkin pie.",
                        "csi_items": [
                            {"item": "pumpkin pie", "category": "food", "start": 7, "end": 18}
                        ],
                    }
                ],
            },
        )
        assert imp.status_code == 201

    # Annotator cannot disable blind mode or view unblinded voting results / export
    assert (
        await client.get(
            f"/api/v1/projects/{proj['id']}/voting/next",
            headers=ann1_headers,
            params={"blind": "false"},
        )
    ).status_code == 403

    prompt = (
        await client.get(
            f"/api/v1/projects/{proj['id']}/voting/next",
            headers=ann1_headers,
        )
    ).json()
    sent_id = prompt["source_sentence_id"]

    assert (
        await client.get(f"/api/v1/sentences/{sent_id}/voting/results", headers=ann1_headers)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/projects/{proj['id']}/voting/export", headers=ann1_headers)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/projects/{proj['id']}/export", headers=ann1_headers)
    ).status_code == 403

    # Reviewer CAN view voting results and export
    assert (
        await client.get(f"/api/v1/sentences/{sent_id}/voting/results", headers=rev_headers)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/projects/{proj['id']}/voting/export", headers=rev_headers)
    ).status_code == 200

    # Annotator 1 creates submission (annotator_id defaults from JWT)
    sub = (
        await client.post(
            "/api/v1/submissions",
            headers=ann1_headers,
            json={
                "source_sentence_id": sent_id,
                "target_culture": "Indian",
                "adapted_text": "We ate gajar halwa.",
                "submit": True,
                "csi_annotations": [
                    {
                        "category_id": cat_id,
                        "source_start_char": 7,
                        "source_end_char": 18,
                        "equivalent_csi": "gajar halwa",
                    }
                ],
            },
        )
    ).json()
    assert sub["annotator_id"] == ann1["id"]

    # Annotator 2 cannot read, edit, or delete Annotator 1's submission
    assert (
        await client.get(f"/api/v1/submissions/{sub['id']}", headers=ann2_headers)
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/submissions/{sub['id']}",
            headers=ann2_headers,
            json={"notes": "hijack"},
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/submissions/{sub['id']}", headers=ann2_headers)
    ).status_code == 403

    # Annotator 2 listing submissions sees only their own (0)
    ann2_list = (await client.get("/api/v1/submissions", headers=ann2_headers)).json()
    assert ann2_list["total"] == 0

    # Reviewer sees it and approves it (reviewed_by_id defaults from JWT)
    rev_list = (await client.get("/api/v1/submissions", headers=rev_headers)).json()
    assert rev_list["total"] == 1
    approved = await client.post(
        f"/api/v1/submissions/{sub['id']}/review",
        headers=rev_headers,
        json={"status": "approved", "review_comment": "Looks great."},
    )
    assert approved.status_code == 200
    assert approved.json()["reviewed_by_id"] == reviewer["id"]
