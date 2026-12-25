"""Aucune saisie ne doit provoquer d'erreur 500, sur TOUTES les routes de l'API.

Pour chaque route : une requête correcte, puis la même avec chaque champ
remplacé par des valeurs invalides ou inattendues. Une saisie acceptée ne doit
pas non plus casser les pages qui la relisent. La base est restaurée après
chaque écriture.

Une nouvelle route qui prend un corps fait échouer le test tant qu'elle n'a
pas d'exemple dans BODIES.
"""
import copy
import json
import os
import re
import shutil
from datetime import datetime, timedelta

import pytest
from anyio.from_thread import start_blocking_portal
from fastapi.testclient import TestClient

from app.core.database import engine
from app.core.ratelimit import reset_rate_limits
from app.main import app
from tests.helpers import create_invitation
from tests.test_org_isolation_all_routes import MARKER, _h, _ids, _seed_org_a
from tests.test_vault import _make_envelope

HUGE = 10 ** 30
SURROGATE = "\ud800"  # JSON valide, impossible à écrire en UTF-8
JUNK = [
    None, True, -1, 0, HUGE, 1e308, float("nan"), float("inf"), "", " ", "zzz", SURROGATE, "a\x00b", "é", "x" * 6000, "-1", "2027-13",
    "2027-01-31", "2027-01-31T10:00:00", "2027-01-31T10:00:00Z", "0001-01-01T00:00:00+14:00",
    "9999-12-31T23:59:59-14:00", [], ["zzz"], [None], {}, {"zzz": "zzz"},
]
QUERY_JUNK = ["", "zzz", "-1", "0", str(HUGE), "2027-13", "2027-1-1", "0000-01", "9999-12", "é", "a\nb"]
PATH_JUNK = ["0", "-1", str(HUGE), "zzz", "é"]

# Appels vers l'extérieur (GitHub, SMTP, horodatage), sans saisie à contrôler
SKIP = {
    "/api/admin/updates/check", "/api/admin/updates/apply", "/api/emails/config/test", "/api/safety-register/seal",
}
# GET sans donnée saisie : inutiles à relire
NO_DATA = {
    "/api/health", "/api/instance", "/api/auth/captcha", "/api/admin/updates", "/api/admin/updates/allowed",
    "/api/auth/mfa/backup-codes", "/api/vault/status", "/api/vault/key", "/api/organization/modules",
}
# Valeurs ordinaires une fois acceptées : inutile de relire toutes les pages
ORDINARY = {repr(v) for v in (True, -1, 0, " ", "é", "-1", "2027-13", "2027-01-31T10:00:00", [], {})} | {"en double"}
# Exemples refusés faute du bon état (code TOTP, coffre déjà créé…) : seul le contrôle des champs est vérifié
REFUSED_EXAMPLES = {
    "POST /api/auth/mfa/login": 401, "POST /api/auth/mfa/verify": 400, "POST /api/auth/mfa/backup-codes": 401,
    "POST /api/auth/mfa/reset": 401, "POST /api/minutes/{minute_id}/publish": 409, "POST /api/vault": 409,
    "POST /api/vault/rotation": 409, "POST /api/join/vault-envelope": 404, "PUT /api/admin/updates/settings": 403,
}
SECRET = "JBSWY3DPEHPK3PXP"


def _bodies(marc_id: int, tom_id: int) -> dict:
    env = _make_envelope()
    section = {"position": 0, "title": "S", "content": "YQ==", "visibility": "partage"}
    encrypted = {**section, "nonce": env["nonce"], "content_digest": env["wrapped_dek"]}
    future = (datetime.now() + timedelta(days=30)).isoformat()
    captcha = {"captcha_id": "c", "captcha_answer": "1"}
    account = {"email": "neuf@x.lu", "first_name": "N", "last_name": "F"}
    return {
        "POST /api/auth/login": {"email": "sophie@testpv.lu", "password": "test123456", **captcha},
        "POST /api/auth/mfa/login": {"mfa_token": "x", "totp_code": "123456"},
        "POST /api/auth/mfa/verify": {"totp_code": "123456"},
        "POST /api/auth/mfa/backup-codes": {"password": "test123456", "code": "123456"},
        "POST /api/auth/mfa/reset": {"password": "test123456", "code": "123456"},
        "POST /api/auth/mfa/disable": {"password": "test123456"},
        "PUT /api/auth/password": {"old_password": "test123456", "new_password": "nouveau-mdp"},
        "PUT /api/auth/profile": {**account, "avatar_url": None, "language": "fr"},
        "POST /api/organizations": {
            "organization_name": "N", "company_name": "N", "employee_count": 50, "admin_email": "n@x.lu",
            "admin_password": "test123456", "admin_first_name": "N", "admin_last_name": "F",
            "admin_delegue_status": "titulaire", "admin_delegue_role": "president", "admin_domain": None, **captcha},
        "POST /api/join": {**account, "email": "iso2@testpv.lu", "password": "test123456",
                           "invitation_code": "JOIN1234", "vault_envelope": None, **captcha},
        "POST /api/invitations": {
            **account, "delegue_status": "titulaire", "delegue_role": "membre", "is_delegue_securite_sante": False,
            "is_delegue_egalite": False, "account_type": "delegation", "access_expires_at": future,
            "vault_envelope": env},
        "POST /api/invitations/batch": {"invitations": [account]},
        "PUT /api/organization/members/{user_id}/access": {"access_expires_at": future},
        "PUT /api/organization": {
            "name": "N", "company_name": "N", "employee_count": 60, "mandate_end_date": future,
            "contact_email": "c@x.lu", "contact_phone": "1", "contact_hours": "1"},
        "PUT /api/organization/modules": {"modules": ["legal"]},
        "PUT /api/organization/logo": {"logo_data": "data:image/png;base64,YQ=="},
        "PUT /api/organization/members/{user_id}/role": {"role": "member"},
        "PUT /api/organization/members/{user_id}/delegue-role": {"delegue_role": "membre"},
        "PUT /api/organization/members/{user_id}/designate": {"field": "egalite", "value": True},
        "PUT /api/organization/permissions": {"matrix": {"salarie": {"notices": "read"}}},
        "POST /api/meetings": {"title": "R", "date": future, "location": "L", "direction_invited": True,
                               "points": [{"description": "P", "order": 1}], "invitee_ids": [tom_id]},
        "POST /api/meetings/{meeting_id}/respond": {"status": "accepted"},
        "POST /api/meetings/{meeting_id}/minutes": {"sections": [encrypted], "dek_version": 1},
        "PUT /api/minutes/{minute_id}/sections": {"sections": [encrypted], "dek_version": 1},
        "POST /api/minutes/{minute_id}/share-links": {"envelope": json.dumps(env), "sections": [{**section, "title": f"Point {MARKER}", "content": env["wrapped_dek"], "nonce": env["nonce"]}], "expires_days": 7},
        "POST /api/minutes/{minute_id}/publish": {"pdf_sha256": "0" * 64},
        "POST /api/time": {"date": "2026-08-10", "hours": 2, "description": "D", "category": "reunion"},
        "POST /api/vault": {**env, "dek_version": 1},
        "PUT /api/vault/key": {**env, "dek_version": 1},
        "PUT /api/vault/recovery-key": {**env, "dek_version": 1},
        "POST /api/vault/members/{user_id}/key": {**env, "dek_version": 1, "replace": True},
        "POST /api/invitations/{invitation_id}/vault-envelope": {**env, "dek_version": 1},
        "POST /api/vault/rotation": {
            "dek_version": 1, "own_key": env, "recovery_key": env, "members": [{"user_id": tom_id, **env}],
            "sections": [{"id": 1, "previous_nonce": env["nonce"], "content": "YQ==", "nonce": env["nonce"],
                          "content_digest": env["wrapped_dek"]}]},
        "POST /api/join/vault-envelope": {"code": "JOIN1234", "email": "iso2@testpv.lu"},
        "PUT /api/emails/config": {
            "enabled": True, "transport_mode": "eml", "from_name": "D", "from_email": "d@x.lu", "reply_to": "d@x.lu",
            "signature": "S", "smtp_host": "h", "smtp_port": 587, "smtp_user": "u", "smtp_password": "p",
            "smtp_use_tls": True, "smtp_use_ssl": False, "direction_email": "dir@x.lu", "remind_days_before": 2},
        "POST /api/consultations": {"title": "Titre", "category": "reglement_interieur", "description": "D",
                                    "response_due": future},
        "PATCH /api/consultations/{consultation_id}": {
            "title": "Titre", "category": "autre", "description": "D", "response_due": future,
            "status": "response_received", "direction_response": "R"},
        "POST /api/workforce-stats": {"semester": "2025-1", "male_count": 60, "female_count": 55},
        "PUT /api/workforce-stats/{stat_id}": {"male_count": 60, "female_count": 55},
        "POST /api/delegate-activities": {"user_id": marc_id, "domain": "securite_sante", "category": "visite",
                                          "description": "Description", "date": "2026-02-03T09:00:00"},
        "POST /api/notices": {"title": "Titre", "body": "Texte", "pinned": False},
        "PUT /api/notices/{post_id}": {"title": "Titre", "body": "Texte", "pinned": True},
        "POST /api/compliance/events": {"event_type": "plenary_assembly", "event_date": "2026-02-03", "notes": "N"},
        "PUT /api/formation/primo/{user_id}": {"is_first_mandate": True},
        "POST /api/safety-register": {"entry_date": "2026-09-01", "location": "L", "description": "Description"},
        "POST /api/safety-register/{entry_id}/countersign": {"chef_service_name": "Chef"},
        "POST /api/safety-register/{entry_id}/void": {"reason": "Raison"},
        "PUT /api/admin/updates/settings": {"upd_check_h": 24, "upd_apply_auto": False},
    }


def _mutations(value):
    """Variantes de `value` : un seul élément remplacé ou retiré à la fois."""
    yield from ((junk, repr(junk)[:40]) for junk in JUNK)
    if isinstance(value, dict):
        for key in value:
            yield {k: v for k, v in value.items() if k != key}, f"sans {key}"
            for changed, label in _mutations(value[key]):
                yield {**value, key: changed}, f"{key} = {label}"
    elif isinstance(value, list) and value:
        yield value * 2, "en double"
        for changed, label in _mutations(value[0]):
            yield [changed, *value[1:]], f"[0] {label}"


def _operations():
    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith("/api") and path not in SKIP:
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                yield method, path, route


def _takes_body(route) -> bool:
    return bool(route.dependant.body_params)


@pytest.fixture
def world(client, db, org_with_users, monkeypatch):
    """Organisation remplie, coffre ouvert ; `call` envoie, note les 500 et restaure la base."""
    t = org_with_users
    _seed_org_a(client, t)
    hs = _h(t["sophie_token"])
    from app.models import User
    ids = {u.email.split("@")[0]: u.id for u in db.query(User)}
    create_invitation(db, "iso2@testpv.lu", t["org_id"], ids["sophie"], "JOIN1234")
    db.query(User).filter(User.id == ids["sophie"]).update({"totp_secret": SECRET, "totp_enabled": True})
    db.commit()
    db.close()
    assert client.post("/api/vault", headers=hs, json=_make_envelope()).status_code == 201
    assert client.put("/api/emails/config", headers=hs, json={"direction_email": "dir@x.lu"}).status_code == 200
    r = client.post("/api/meetings", headers=hs, json={
        "title": "Sans PV", "date": "2027-03-01T10:00:00", "invitee_ids": [ids["sophie"]]})
    ids["meeting"] = r.json()["id"]
    minute_id = _ids("minute_id", t["org_id"])[0]
    with engine.begin() as c:
        c.exec_driver_sql("UPDATE minute_sections SET visibility = 'partage'")
    assert client.post(f"/api/minutes/{minute_id}/validate", headers=_h(t["marc_token"])).status_code == 200
    # Le captcha est contrôlé ailleurs ; ici il masquerait les champs suivants.
    for module in ("auth", "organization"):
        monkeypatch.setattr(f"app.routes.{module}.validate_captcha", lambda *_: True)

    quiet = TestClient(app, raise_server_exceptions=False)
    path = engine.url.database
    saved = f"{path}.saved"
    engine.dispose()
    shutil.copyfile(path, saved)
    readers = [p for m, p, r in _operations() if m == "GET" and "{" not in p and p not in NO_DATA]
    failures: dict[str, list[str]] = {}

    def call(method, url, label, template, body=None, **kwargs):
        reset_rate_limits()
        content = None if body is None else json.dumps(body[0])
        r = quiet.request(method, url, headers={**hs, "Content-Type": "application/json"}, content=content, **kwargs)
        if r.status_code >= 500:
            failures.setdefault(f"{method} {template}", []).append(label)
        if method != "GET":
            if r.status_code < 300 and body is not None and label.split(" = ")[-1].removeprefix("[0] ") not in ORDINARY:
                token = r.json().get("access_token") if r.headers.get("content-type") == "application/json" else None
                h = _h(token) if token else hs
                for reader in readers:
                    if quiet.get(reader, headers=h, params={"year": 2026} if "annual" in reader else None).status_code >= 500:
                        failures.setdefault(f"{method} {template}", []).append(f"{label} → casse GET {reader}")
            if r.status_code < 300 or r.status_code >= 500:
                engine.dispose()
                shutil.copyfile(saved, path)
        return r

    # Une seule boucle d'événements pour toutes les requêtes : deux fois plus rapide
    with start_blocking_portal() as portal:
        quiet.portal = portal
        yield t, ids, call, failures
    engine.dispose()
    os.unlink(saved)


def _report(failures):
    return "\n".join(f"{route} ({len(labels)}) : " + " | ".join(labels[:12]) for route, labels in failures.items())


def test_every_route_with_a_body_has_an_example():
    missing = [f"{m} {p}" for m, p, r in _operations() if _takes_body(r) and f"{m} {p}" not in _bodies(0, 0)]
    assert not missing, f"Routes sans exemple de corps : {missing}"


@pytest.mark.parametrize("key", list(_bodies(0, 0)))
def test_invalid_bodies_never_cause_a_500(world, key):
    t, ids, call, failures = world
    body = _bodies(ids["marc"], ids["tom"])[key]
    method, template = key.split(" ")
    param = re.search(r"{(\w+)}", template)
    url = template
    if param:
        wanted = {"user_id": ids["tom"], "meeting_id": ids["meeting"]}
        url = template.replace(param[0], str(wanted.get(param[1]) or _ids(param[1], t["org_id"])[-1]))
    r = call(method, url, "exemple correct", template, body=[body])
    assert r.status_code < 300 or r.status_code == REFUSED_EXAMPLES.get(key), f"exemple refusé : {r.status_code} {r.text}"
    for changed, label in _mutations(copy.deepcopy(body)):
        call(method, url, label, template, body=[changed])
    assert not failures, "Erreurs 500 :\n" + _report(failures)


def test_invalid_urls_never_cause_a_500(world):
    t, ids, call, failures = world
    for method, template, route in _operations():
        if "{" in template:
            for junk in PATH_JUNK:
                call(method, re.sub(r"{\w+}", junk, template), junk, template, body=[{}] if _takes_body(route) else None)
        for query in route.dependant.query_params:
            for junk in QUERY_JUNK:
                call(method, template, f"{query.name}={junk!r}", template, params={query.name: junk})
    assert not failures, "Erreurs 500 :\n" + _report(failures)
