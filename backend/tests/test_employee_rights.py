"""Salarié non élu (invité en masse) : ni réunions, ni PV, ni coffre."""

import base64

import pytest

from app.core.permissions import init_default_permissions
from app.core.security import create_access_token
from tests.helpers import create_invitation, create_org, create_user, fetch_captcha
from tests.test_vault import _make_envelope


def _h(user):
    return {"Authorization": "Bearer " + create_access_token(
        {"sub": str(user.id), "typ": "access", "ver": user.token_version or 0})}


@pytest.fixture
def people(db):
    org = create_org(db)

    def make(email, **kw):
        return create_user(db, email, "Passw0rd!x", org.id, **kw)

    return {
        "org": org,
        "admin": make("admin@x.lu", role="admin", delegue_role="president"),
        "vp": make("vp@x.lu", delegue_role="vice_president"),
        "delegate": make("delegue@x.lu"),
        "employee": make("salarie@x.lu", delegue_status="employe"),
        "other": make("collegue@x.lu", delegue_status="employe"),
        "dss": make("dss@x.lu", delegue_status="employe", is_delegue_securite_sante=True),
        "rh": make("rh@x.lu", delegue_status="employe", account_type="rh"),
    }


def _minute(client, author):
    meeting = client.post("/api/meetings", headers=_h(author),
                          json={"title": "Réunion", "date": "2026-06-01T10:00:00"}).json()
    r = client.post(f"/api/meetings/{meeting['id']}/minutes", headers=_h(author), json={"sections": [
        {"position": 0, "title": "S", "visibility": "partage", "content": base64.b64encode(b"x").decode()}]})
    assert r.status_code == 201
    return meeting["id"], r.json()["id"]


@pytest.mark.parametrize("stored", [False, True])
def test_employee_reads_public_information_only(client, db, people, stored):
    if stored:
        init_default_permissions(people["org"].id, db)
    meeting_id, minute_id = _minute(client, people["admin"])
    h = _h(people["employee"])
    for path in ("/api/meetings", "/api/minutes", f"/api/minutes/{minute_id}", "/api/time",
                 "/api/consultations", "/api/vault/status"):
        assert client.get(path, headers=h).status_code == 403, path
    assert client.put(f"/api/minutes/{minute_id}/sections", headers=h, json={"sections": []}).status_code == 403
    assert client.delete(f"/api/meetings/{meeting_id}", headers=h).status_code == 403
    for path in ("/api/notices", "/api/compliance/overview", "/api/organization/members"):
        assert client.get(path, headers=h).status_code == 200, path


def test_employee_sees_delegates_but_not_other_employees(client, people):
    emails = {m["email"] for m in client.get("/api/organization/members", headers=_h(people["employee"])).json()}
    assert emails == {"admin@x.lu", "vp@x.lu", "delegue@x.lu", "dss@x.lu", "salarie@x.lu"}
    assert len(client.get("/api/organization/members", headers=_h(people["delegate"])).json()) == 7


def test_menu_lists_only_accessible_modules(client, people):
    def modules(who):
        return set(client.get("/api/dashboard", headers=_h(people[who])).json()["organization"]["enabled_modules"])

    assert modules("employee") == {"notices", "contact", "legal", "compliance"}
    assert "meetings" in modules("delegate") and "meetings" in modules("dss")
    assert modules("rh") == {"safety_register", "delegate_activities", "workforce_stats"}


def test_non_elected_safety_delegate_keeps_access(client, people):
    assert client.get("/api/meetings", headers=_h(people["dss"])).status_code == 200


def test_validated_minutes_only_edited_by_author_or_bureau(client, people):
    _, minute_id = _minute(client, people["admin"])
    url = f"/api/minutes/{minute_id}/sections"
    body = {"sections": [{"position": 0, "title": "S", "visibility": "partage",
                          "content": base64.b64encode(b"y").decode()}]}
    assert client.put(url, headers=_h(people["delegate"]), json=body).status_code == 200  # brouillon
    assert client.post(f"/api/minutes/{minute_id}/validate", headers=_h(people["vp"])).status_code == 200
    assert client.put(url, headers=_h(people["delegate"]), json={"sections": []}).status_code == 403
    assert client.put(url, headers=_h(people["vp"]), json=body).status_code == 200


def test_vault_key_is_for_delegates(client, db, people):
    admin = _h(people["admin"])
    assert client.post("/api/vault", headers=admin, json=_make_envelope()).status_code == 201

    def grant(who, by=admin):
        return client.post(f"/api/vault/members/{people[who].id}/key", headers=by, json=_make_envelope()).status_code

    assert grant("employee") == 400
    assert grant("rh") == 400
    assert grant("vp", by=_h(people["delegate"])) == 403
    assert grant("delegate") == 201
    assert grant("delegate") == 409
    assert client.get("/api/vault/status", headers=_h(people["delegate"])).json()["has_key"] is True

    inv = create_invitation(db, "nouveau@x.lu", people["org"].id, people["admin"].id, delegue_status="employe")
    assert client.post(f"/api/invitations/{inv.id}/vault-envelope", headers=admin,
                       json=_make_envelope()).status_code == 400


def test_invitee_gets_the_vault_when_joining(client, db, people):
    """Parcours complet, sans compte : enveloppe de l'invitation, puis inscription."""
    from datetime import datetime, timedelta

    admin = _h(people["admin"])
    client.post("/api/vault", headers=admin, json=_make_envelope())
    code, email = "ABCDEFGH23456789ABCDEFGH23", "nouveau@x.lu"
    inv = create_invitation(db, email, people["org"].id, people["admin"].id, code=code)
    ask = {"code": code, "email": email}
    assert client.post("/api/join/vault-envelope", json=ask).status_code == 404  # pas encore d'enveloppe
    env = _make_envelope()
    assert client.post(f"/api/invitations/{inv.id}/vault-envelope", headers=admin, json=env).status_code == 201

    r = client.post("/api/join/vault-envelope", json=ask)
    assert r.status_code == 200 and r.json()["wrapped_dek"] == env["wrapped_dek"]
    assert client.post("/api/join/vault-envelope", json={**ask, "code": "X" * 26}).status_code == 400

    inv.expires_at = datetime.now() - timedelta(days=1)
    db.commit()
    assert client.post("/api/join/vault-envelope", json=ask).status_code == 400
    inv.expires_at = None
    db.commit()

    cid, ans = fetch_captcha(client)
    r = client.post("/api/join", json={
        "email": email, "password": "Passw0rd!x", "first_name": "N", "last_name": "V", "invitation_code": code,
        "captcha_id": cid, "captcha_answer": ans, "vault_envelope": _make_envelope()})
    assert r.status_code == 201
    me = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/vault/status", headers=me).json()["has_key"] is True


def test_join_envelope_is_rate_limited(client):
    ask = {"code": "X" * 26, "email": "personne@x.lu"}
    assert [client.post("/api/join/vault-envelope", json=ask).status_code for _ in range(11)][-1] == 429


def test_meeting_with_minutes_cannot_be_deleted(client, people):
    meeting_id, minute_id = _minute(client, people["admin"])
    r = client.delete(f"/api/meetings/{meeting_id}", headers=_h(people["admin"]))
    assert r.status_code == 409 and "PV" in r.json()["detail"]
    assert client.get(f"/api/minutes/{minute_id}", headers=_h(people["admin"])).status_code == 200


def test_new_meeting_does_not_inherit_orphan_minutes(client, db, people):
    from app.models.meeting import Meeting

    meeting_id, _ = _minute(client, people["admin"])
    db.query(Meeting).filter(Meeting.id == meeting_id).delete()
    db.commit()
    r = client.post("/api/meetings", headers=_h(people["admin"]),
                    json={"title": "Autre", "date": "2026-07-01T10:00:00"})
    assert r.status_code == 201 and r.json()["id"] != meeting_id
    assert client.get(f"/api/meetings/{r.json()['id']}/minute", headers=_h(people["admin"])).status_code == 404


def test_admin_role_guards(client, people):
    admin = _h(people["admin"])

    def set_role(who, role):
        return client.put(f"/api/organization/members/{people[who].id}/role", headers=admin,
                          json={"role": role}).status_code

    assert set_role("admin", "member") == 400  # dernier administrateur
    assert set_role("rh", "admin") == 400      # compte extérieur
    assert set_role("vp", "admin") == 200
    assert set_role("admin", "member") == 200
