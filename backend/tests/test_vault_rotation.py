"""Changement de la clé du coffre : tout ou rien, et l'ancienne clé ne sert plus."""
import base64
import json
import os

import pytest

from app.models.minute import Minute, MinuteSection
from app.models.vault_key import VaultKey
from tests.test_vault import _make_envelope


def b64(n):
    return base64.b64encode(os.urandom(n)).decode()


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _section(title="S", size=40, visibility="partage"):
    return {"position": 0, "title": title, "content": b64(size), "nonce": b64(12),
            "content_digest": b64(32), "visibility": visibility}


@pytest.fixture
def vault(client, db, org_with_users):
    """Coffre de Sophie (présidente), clé donnée à Tom, un PV chiffré et validé."""
    t = org_with_users
    hs = _h(t["sophie_token"])
    assert client.post("/api/vault", headers=hs, json=_make_envelope()).status_code == 201
    from app.models import User
    tom = db.query(User).filter(User.email == "tom@testpv.lu").one()
    assert client.post(f"/api/vault/members/{tom.id}/key", headers=hs, json=_make_envelope()).status_code == 201
    meeting = client.post("/api/meetings", headers=hs, json={
        "title": "Réunion", "date": "2027-03-01T10:00:00", "meeting_type": "ordinaire"}).json()
    r = client.post(f"/api/meetings/{meeting['id']}/minutes", headers=hs, json={"sections": [_section()]})
    assert r.status_code == 201, r.text
    minute = r.json()
    assert client.post(f"/api/minutes/{minute['id']}/validate", headers=_h(t["marc_token"])).status_code == 200
    return {**t, "tom_id": tom.id, "minute_id": minute["id"], "meeting_id": meeting["id"]}


def _payload(client, token):
    m = client.get("/api/vault/rotation", headers=_h(token))
    assert m.status_code == 200, m.text
    m = m.json()
    return {
        "dek_version": m["dek_version"],
        "own_key": _make_envelope(),
        "recovery_key": {**_make_envelope(), "kdf_params": json.dumps({"algo": "pbkdf2", "iterations": 210000})},
        "members": [{"user_id": u["user_id"], **_make_envelope()} for u in m["members"]],
        "sections": [{"id": s["id"], "previous_nonce": s["nonce"], "nonce": b64(12), "content_digest": b64(32),
                      "content": b64(len(base64.b64decode(s["content"])))} for s in m["sections"]],
    }


def _snapshot(db):
    db.expire_all()
    return (
        [(s.id, s.content, s.nonce, s.content_digest) for s in db.query(MinuteSection).order_by(MinuteSection.id)],
        sorted((k.user_id or 0, k.invitation_id or 0, k.wrapped_dek, k.dek_version) for k in db.query(VaultKey)),
    )


def _rotate(client, token, body=None):
    return client.post("/api/vault/rotation", headers=_h(token), json=body or _payload(client, token))


def test_rotation_replaces_everything_and_keeps_the_minute_validated(client, db, vault):
    before = db.get(Minute, vault["minute_id"]).updated_at
    client.put("/api/vault/recovery-key", headers=_h(vault["sophie_token"]), json=_make_envelope())
    body = _payload(client, vault["sophie_token"])
    assert [m["user_id"] for m in body["members"]] == [vault["tom_id"]]

    r = _rotate(client, vault["sophie_token"], body)
    assert r.status_code == 200, r.text
    assert r.json() == {"enabled": True, "has_key": True, "dek_version": 2, "recovery_enabled": True}

    db.expire_all()
    section = db.query(MinuteSection).one()
    assert base64.b64encode(section.content).decode() == body["sections"][0]["content"]
    minute = db.get(Minute, vault["minute_id"])
    assert (minute.status.value, minute.dek_version, minute.updated_at) == ("valide", 2, before)

    own = client.get("/api/vault/key", headers=_h(vault["sophie_token"])).json()
    assert own["wrapped_dek"] == body["own_key"]["wrapped_dek"]
    assert own["recovery_wrapped_dek"] == body["recovery_key"]["wrapped_dek"]
    tom = client.get("/api/vault/key", headers=_h(vault["tom_token"])).json()
    assert (tom["wrapped_dek"], tom["dek_version"]) == (body["members"][0]["wrapped_dek"], 2)

    # Une deuxième rotation reste possible.
    assert _rotate(client, vault["sophie_token"]).json()["dek_version"] == 3


def test_only_the_bureau_can_rotate(client, vault):
    assert client.get("/api/vault/rotation", headers=_h(vault["tom_token"])).status_code == 403
    assert _rotate(client, vault["tom_token"], _payload(client, vault["sophie_token"])).status_code == 403
    # Marc est au bureau, mais n'a pas la clé
    assert client.get("/api/vault/rotation", headers=_h(vault["marc_token"])).status_code == 404


@pytest.mark.parametrize("change, status", [
    (lambda b: b["sections"].clear(), 409),
    (lambda b: b["members"].clear(), 409),
    (lambda b: b["sections"].append(dict(b["sections"][0])), 409),
    (lambda b: b["sections"][0].update(previous_nonce=b64(12)), 409),
    (lambda b: b["sections"][0].update(content=b64(20)), 400),
    (lambda b: b["sections"][0].update(content="%%%"), 400),
    (lambda b: b["sections"][0].update(nonce=b["sections"][0]["previous_nonce"]), 400),
    (lambda b: b["sections"][0].update(content_digest=b64(8)), 400),
    (lambda b: b["own_key"].update(wrapped_dek=b64(8)), 422),
    (lambda b: b.update(dek_version=7), 409),
])
def test_incomplete_or_outdated_rotation_changes_nothing(client, db, vault, change, status):
    before = _snapshot(db)
    body = _payload(client, vault["sophie_token"])
    change(body)
    assert _rotate(client, vault["sophie_token"], body).status_code == status
    assert _snapshot(db) == before


def test_minute_saved_during_the_preparation_stops_the_rotation(client, db, vault):
    body = _payload(client, vault["sophie_token"])
    r = client.put(f"/api/minutes/{vault['minute_id']}/sections", headers=_h(vault["tom_token"]),
                   json={"sections": [_section("Autre")]})
    if r.status_code == 403:  # PV validé : seul le bureau peut le modifier
        r = client.put(f"/api/minutes/{vault['minute_id']}/sections", headers=_h(vault["sophie_token"]),
                       json={"sections": [_section("Autre")]})
    assert r.status_code == 200, r.text
    before = _snapshot(db)
    assert _rotate(client, vault["sophie_token"], body).status_code == 409
    assert _snapshot(db) == before


def test_browser_still_holding_the_old_key_cannot_write(client, db, vault):
    hs = _h(vault["sophie_token"])
    assert _rotate(client, vault["sophie_token"]).status_code == 200
    before = _snapshot(db)

    url = f"/api/minutes/{vault['minute_id']}/sections"
    invitation = client.post("/api/invitations", headers=hs, json={
        "email": "n@testpv.lu", "first_name": "N", "last_name": "N", "delegue_status": "titulaire",
        "delegue_role": "membre"}).json()
    stale = [
        client.put(url, headers=hs, json={"sections": [_section()]}),                    # page d'avant la mise à jour
        client.put(url, headers=hs, json={"sections": [_section()], "dek_version": 1}),
        client.put("/api/vault/key", headers=hs, json={**_make_envelope(), "dek_version": 1}),
        client.put("/api/vault/recovery-key", headers=hs, json={**_make_envelope(), "dek_version": 1}),
        client.post(f"/api/vault/members/{vault['tom_id']}/key", headers=hs,
                    json={**_make_envelope(), "dek_version": 1, "replace": True}),
        client.post(f"/api/invitations/{invitation['id']}/vault-envelope", headers=hs, json=_make_envelope()),
    ]
    for r in stale:
        assert r.status_code == 409, r.request.url
        assert r.headers["X-Vault-Key-Changed"] == "1"
    assert _snapshot(db) == before

    assert client.put(url, headers=hs, json={"sections": [_section()], "dek_version": 2}).status_code == 200
    assert client.put("/api/vault/key", headers=hs, json={**_make_envelope(), "dek_version": 2}).status_code == 200


def test_pending_invitation_and_removed_member_lose_the_vault(client, db, vault):
    from app.models import Invitation
    from tests.helpers import create_invitation, fetch_captcha
    hs = _h(vault["sophie_token"])
    create_invitation(db, "lea@testpv.lu", vault["org_id"], 1, "LEA12345")
    invitation = db.query(Invitation).filter(Invitation.email == "lea@testpv.lu").one()
    assert client.post(f"/api/invitations/{invitation.id}/vault-envelope", headers=hs, json=_make_envelope()).status_code == 201
    assert client.delete(f"/api/organization/members/{vault['tom_id']}", headers=hs).status_code == 200

    material = client.get("/api/vault/rotation", headers=hs).json()
    assert material["members"] == [] and material["pending_invitations"] == 1
    assert _rotate(client, vault["sophie_token"]).status_code == 200
    assert [k.user_id for k in db.query(VaultKey)] != [vault["tom_id"]] and db.query(VaultKey).count() == 1

    lea = {"email": "lea@testpv.lu", "password": "test123456", "first_name": "Léa", "last_name": "B",
           "invitation_code": "LEA12345"}

    def join(**extra):
        cid, ans = fetch_captcha(client)
        return client.post("/api/join", json={**lea, "captcha_id": cid, "captcha_answer": ans, **extra})

    # Enveloppe obtenue avant le changement : refusée, l'invitation reste utilisable.
    assert join(vault_envelope=_make_envelope()).status_code == 409
    assert join().status_code in (200, 201)


def test_rotation_refused_on_the_demo(client, db, vault):
    db.query(VaultKey).filter(VaultKey.user_id == vault["tom_id"]).update({"reset_envelope": "{}"})
    db.commit()
    assert client.get("/api/vault/rotation", headers=_h(vault["sophie_token"])).status_code == 403


def test_bureau_can_give_a_new_code_to_a_member_who_lost_theirs(client, vault):
    url, hs = f"/api/vault/members/{vault['tom_id']}/key", _h(vault["sophie_token"])
    env = _make_envelope()
    assert client.post(url, headers=hs, json=env).status_code == 409
    assert client.post(url, headers=hs, json={**env, "replace": True}).status_code == 201
    assert client.get("/api/vault/key", headers=_h(vault["tom_token"])).json()["wrapped_dek"] == env["wrapped_dek"]
