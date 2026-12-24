"""MFA obligatoire pour les comptes privilégiés (admin, bureau) — audit SEC-03, v2026.12.002."""

import pyotp

from app.core.database import SessionLocal
from app.models import Organization, User


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_bureau_without_mfa_is_limited_to_setup(client, org_with_users, monkeypatch):
    monkeypatch.setenv("SD_REQUIRE_PRIVILEGED_MFA", "1")
    h = _h(org_with_users["sophie_token"])  # présidente, sans MFA

    r = client.get("/api/meetings", headers=h)
    assert r.status_code == 403
    assert r.headers.get("X-MFA-Setup-Required") == "1"

    me = client.get("/api/auth/me", headers=h)
    assert me.status_code == 200 and me.json()["mfa_setup_required"] is True
    dash = client.get("/api/dashboard", headers=h)
    assert dash.status_code == 200 and dash.json()["user"]["mfa_setup_required"] is True

    # Activation du MFA → accès rétabli
    setup = client.post("/api/auth/mfa/setup", headers=h)
    assert setup.status_code == 200
    code = pyotp.TOTP(setup.json()["secret"]).now()
    assert client.post("/api/auth/mfa/verify", headers=h, json={"totp_code": code}).status_code == 200
    assert client.get("/api/meetings", headers=h).status_code == 200
    assert client.get("/api/auth/me", headers=h).json()["mfa_setup_required"] is False

    # Un compte privilégié ne peut plus désactiver son MFA
    r = client.post("/api/auth/mfa/disable", headers=h, json={"password": "test123456"})
    assert r.status_code == 403


def test_simple_member_not_affected(client, org_with_users, monkeypatch):
    monkeypatch.setenv("SD_REQUIRE_PRIVILEGED_MFA", "1")
    h = _h(org_with_users["tom_token"])  # membre simple
    assert client.get("/api/meetings", headers=h).status_code == 200
    assert client.get("/api/auth/me", headers=h).json()["mfa_setup_required"] is False


def test_policy_can_be_disabled(client, org_with_users, monkeypatch):
    monkeypatch.setenv("SD_REQUIRE_PRIVILEGED_MFA", "0")
    assert client.get("/api/meetings", headers=_h(org_with_users["sophie_token"])).status_code == 200


def test_exempt_org(client, org_with_users, monkeypatch):
    monkeypatch.setenv("SD_REQUIRE_PRIVILEGED_MFA", "1")
    db = SessionLocal()
    slug = db.get(Organization, org_with_users["org_id"]).slug
    db.close()
    monkeypatch.setenv("SD_MFA_EXEMPT_ORGS", f"autre, {slug}")
    assert client.get("/api/meetings", headers=_h(org_with_users["sophie_token"])).status_code == 200


def test_login_flags_setup_required(client, org_with_users, monkeypatch):
    from tests.helpers import fetch_captcha

    monkeypatch.setenv("SD_REQUIRE_PRIVILEGED_MFA", "1")
    cid, ans = fetch_captcha(client)
    r = client.post("/api/auth/login", json={"email": "sophie@testpv.lu", "password": "test123456",
                                              "captcha_id": cid, "captcha_answer": ans})
    assert r.status_code == 200 and r.json()["mfa_setup_required"] is True
