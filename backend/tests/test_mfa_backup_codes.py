"""Codes de secours MFA, changement de téléphone et réinitialisation."""

import pyotp
import pytest

from app.models import MfaBackupCode, User
from tests.helpers import create_org, create_user, fetch_captcha

PASSWORD = "Passw0rd!x"
EMAIL = "admin@x.lu"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _login(client, email=EMAIL):
    cid, ans = fetch_captcha(client)
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD,
                                             "captcha_id": cid, "captcha_answer": ans})
    assert r.status_code == 200, r.json()
    return r.json()


def _second_step(client, code, email=EMAIL):
    return client.post("/api/auth/mfa/login",
                       json={"mfa_token": _login(client, email)["mfa_token"], "totp_code": code})


def _enable(client, token):
    secret = client.post("/api/auth/mfa/setup", headers=_h(token)).json()["secret"]
    r = client.post("/api/auth/mfa/verify", headers=_h(token), json={"totp_code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200
    return secret, r.json()["backup_codes"]


@pytest.fixture
def org(db, monkeypatch):
    monkeypatch.setenv("SD_REQUIRE_PRIVILEGED_MFA", "1")
    org = create_org(db)
    create_user(db, EMAIL, PASSWORD, org.id, role="admin", delegue_role="president")
    return org


@pytest.fixture
def account(client, org):
    token = _login(client)["access_token"]
    secret, codes = _enable(client, token)
    return {"token": token, "secret": secret, "codes": codes, "org": org}


def test_codes_are_created_with_mfa_and_stored_hashed(client, db, account):
    assert len(set(account["codes"])) == 10
    stored = {row.code_hash for row in db.query(MfaBackupCode).all()}
    assert len(stored) == 10
    assert not any(c in h or c.replace("-", "") in h for c in account["codes"] for h in stored)
    r = client.get("/api/auth/mfa/backup-codes", headers=_h(account["token"]))
    assert r.json() == {"remaining": 10}


def test_code_replaces_the_phone_once(client, account):
    code = account["codes"][0]
    r = _second_step(client, code.lower().replace("-", " "))
    assert r.status_code == 200
    h = _h(r.json()["access_token"])
    assert client.get("/api/meetings", headers=h).status_code == 200
    assert client.get("/api/auth/mfa/backup-codes", headers=h).json() == {"remaining": 9}
    assert _second_step(client, code).status_code == 401
    assert _second_step(client, pyotp.TOTP(account["secret"]).now()).status_code == 200


def test_code_of_another_account_is_refused(client, db, account):
    create_user(db, "autre@x.lu", PASSWORD, account["org"].id, totp_enabled=True, totp_secret=pyotp.random_base32())
    assert _second_step(client, account["codes"][0], email="autre@x.lu").status_code == 401


def test_wrong_backup_codes_lock_the_account(client, account):
    assert [_second_step(client, "AAAAA-AAAAA").status_code for _ in range(5)] == [401] * 5
    assert _second_step(client, account["codes"][0]).status_code == 429


def test_new_codes_replace_the_old_ones(client, account):
    h = _h(account["token"])
    body = {"password": PASSWORD, "code": pyotp.TOTP(account["secret"]).now()}
    assert client.post("/api/auth/mfa/backup-codes", headers=h, json={**body, "password": "faux"}).status_code == 401
    assert client.post("/api/auth/mfa/backup-codes", headers=h, json={**body, "code": "000000"}).status_code == 401
    r = client.post("/api/auth/mfa/backup-codes", headers=h, json=body)
    assert r.status_code == 200 and len(r.json()["backup_codes"]) == 10
    assert _second_step(client, account["codes"][0]).status_code == 401
    assert _second_step(client, r.json()["backup_codes"][0]).status_code == 200


def test_lost_phone_full_recovery(client, account):
    """Seul administrateur, téléphone perdu : il se débloque sans aide."""
    token = _second_step(client, account["codes"][0]).json()["access_token"]
    refused = client.post("/api/auth/mfa/disable", headers=_h(token), json={"password": PASSWORD})
    assert refused.status_code == 403  # MFA obligatoire : on le remplace, on ne le retire pas

    r = client.post("/api/auth/mfa/reset", headers=_h(token),
                    json={"password": PASSWORD, "code": account["codes"][1]})
    assert r.status_code == 200 and r.json()["mfa_setup_required"] is True
    new = r.json()["access_token"]
    assert client.get("/api/auth/me", headers=_h(token)).status_code == 401  # anciennes sessions fermées
    assert client.get("/api/meetings", headers=_h(new)).status_code == 403   # tant que le MFA manque

    secret, codes = _enable(client, new)
    assert client.get("/api/meetings", headers=_h(new)).status_code == 200
    assert _second_step(client, account["codes"][2]).status_code == 401
    assert _second_step(client, pyotp.TOTP(secret).now()).status_code == 200
    assert len(codes) == 10


def test_admin_resets_a_member(client, db, account):
    member = create_user(db, "vp@x.lu", PASSWORD, account["org"].id, delegue_role="vice_president")
    member_token = _login(client, "vp@x.lu")["access_token"]
    _, member_codes = _enable(client, member_token)
    stranger = create_user(db, "ailleurs@y.lu", PASSWORD, create_org(db, "Autre").id,
                           totp_enabled=True, totp_secret=pyotp.random_base32())
    admin_id = db.query(User).filter(User.email == EMAIL).one().id

    def reset(user_id, token):
        return client.post(f"/api/organization/members/{user_id}/mfa-reset", headers=_h(token)).status_code

    assert reset(admin_id, member_token) == 403
    assert reset(admin_id, account["token"]) == 400
    assert reset(stranger.id, account["token"]) == 404
    assert reset(member.id, account["token"]) == 200
    assert client.get("/api/auth/me", headers=_h(member_token)).status_code == 401
    assert db.query(MfaBackupCode).filter(MfaBackupCode.user_id == member.id).count() == 0
    assert len(member_codes) == 10

    again = _login(client, "vp@x.lu")
    assert again["mfa_required"] is False and again["mfa_setup_required"] is True
    assert reset(member.id, account["token"]) == 400


def test_server_script_for_a_sole_admin(client, account, capsys):
    from scripts.reset_mfa import main

    assert main(["inconnu@x.lu"]) == 1
    assert main([EMAIL.upper()]) == 0
    assert "MFA retiré" in capsys.readouterr().out
    assert _login(client)["mfa_setup_required"] is True


def test_host_header_does_not_bypass_mandatory_mfa(client, org):
    h = _h(_login(client)["access_token"])
    assert client.get("/api/meetings", headers=h).status_code == 403
    assert client.get("/api/meetings", headers={**h, "Host": "x/api/auth/me?"}).status_code in (400, 403)
