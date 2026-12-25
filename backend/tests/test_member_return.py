"""Un membre retiré revient avec une nouvelle invitation, sans ses anciens accès."""
import os

import sqlalchemy as sa

from app.models import Invitation, User
from app.models.vault_key import VaultKey
from tests.helpers import create_invitation, create_org, create_user, fetch_captcha
from tests.test_migration_0025_register_chain_unique import _alembic, _db
from tests.test_vault import _make_envelope

TOM = "tom@testpv.lu"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _join(client, code, email=TOM, **extra):
    cid, ans = fetch_captcha(client)
    return client.post("/api/join", json={
        "email": email, "password": "nouveau-mdp", "first_name": "Tom", "last_name": "Retour",
        "invitation_code": code, "captcha_id": cid, "captcha_answer": ans, **extra})


def _login(client, password):
    cid, ans = fetch_captcha(client)
    return client.post("/api/auth/login", json={
        "email": TOM, "password": password, "captcha_id": cid, "captcha_answer": ans})


def _tom(db):
    db.expire_all()
    return db.query(User).filter(User.email == TOM).one()


def _pending(db):
    return db.query(Invitation).filter(Invitation.is_used == False, Invitation.email == TOM).one()  # noqa: E712


def _remove(client, t, user_id):
    r = client.delete(f"/api/organization/members/{user_id}", headers=_h(t["sophie_token"]))
    assert r.status_code == 200, r.text


def test_removed_member_returns_to_the_same_account_without_old_access(client, db, org_with_users):
    t = org_with_users
    tom = _tom(db)
    tom_id = tom.id
    tom.role, tom.totp_enabled, tom.totp_secret = "admin", True, "JBSWY3DPEHPK3PXP"
    db.commit()
    _remove(client, t, tom_id)

    create_invitation(db, TOM, t["org_id"], 1, "RETOUR12", delegue_status="suppleant")
    r = _join(client, "RETOUR12")
    assert r.status_code == 201, r.text
    assert client.get("/api/auth/me", headers=_h(r.json()["access_token"])).status_code == 200
    assert client.get("/api/auth/me", headers=_h(t["tom_token"])).status_code == 401
    assert _login(client, "test123456").status_code == 401
    assert _login(client, "nouveau-mdp").status_code == 200

    tom = _tom(db)
    assert (tom.id, tom.is_active, tom.last_name) == (tom_id, True, "Retour")
    assert (tom.role.value, tom.delegue_status.value) == ("member", "suppleant")
    assert not tom.totp_enabled and tom.totp_secret is None
    assert _join(client, "RETOUR12").status_code == 400  # code à usage unique


def test_active_or_foreign_account_is_still_refused(client, db, org_with_users):
    t = org_with_users
    create_invitation(db, TOM, t["org_id"], 1, "ACTIF123")
    assert _join(client, "ACTIF123").status_code == 409

    other = create_org(db, name="Autre")
    gone = create_user(db, "parti@x.lu", "test123456", other.id)
    gone.is_active = False
    db.commit()
    create_invitation(db, "parti@x.lu", t["org_id"], 1, "AUTRE123")
    assert _join(client, "AUTRE123", email="parti@x.lu").status_code == 409
    db.expire_all()
    assert not gone.is_active and gone.organization_id == other.id


def test_removal_cancels_older_invitations(client, db, org_with_users):
    t = org_with_users
    create_invitation(db, TOM, t["org_id"], 1, "ANCIEN12")
    invitation = _pending(db)
    hs = _h(t["sophie_token"])
    assert client.post("/api/vault", headers=hs, json=_make_envelope()).status_code == 201
    assert client.post(f"/api/invitations/{invitation.id}/vault-envelope", headers=hs, json=_make_envelope()).status_code == 201
    _remove(client, t, _tom(db).id)
    assert _join(client, "ANCIEN12").status_code == 400
    assert not _tom(db).is_active
    assert db.query(VaultKey).filter(VaultKey.invitation_id.isnot(None)).count() == 0


def test_vault_key_is_replaced_or_kept(client, db, org_with_users):
    t = org_with_users
    hs = _h(t["sophie_token"])
    tom_id = _tom(db).id
    assert client.post("/api/vault", headers=hs, json=_make_envelope()).status_code == 201
    assert client.post(f"/api/vault/members/{tom_id}/key", headers=hs, json=_make_envelope()).status_code == 201

    def keys():
        db.expire_all()
        return [k.wrapped_dek for k in db.query(VaultKey).filter(VaultKey.user_id == tom_id)]

    old = keys()
    _remove(client, t, tom_id)
    create_invitation(db, TOM, t["org_id"], 1, "SANS1234")
    assert _join(client, "SANS1234").status_code == 201
    assert keys() == old

    _remove(client, t, tom_id)
    create_invitation(db, TOM, t["org_id"], 1, "AVEC1234")
    invitation = _pending(db)
    assert client.post(f"/api/invitations/{invitation.id}/vault-envelope", headers=hs, json=_make_envelope()).status_code == 201
    assert _join(client, "AVEC1234", vault_envelope=_make_envelope()).status_code == 201
    assert len(keys()) == 1 and keys() != old


def test_batch_accepts_a_removed_member_only(client, db, org_with_users):
    t = org_with_users
    body = {"invitations": [{"email": TOM, "first_name": "Tom", "last_name": "R"}]}
    send = lambda: client.post("/api/invitations/batch", headers=_h(t["sophie_token"]), json=body).json()  # noqa: E731
    assert send()["created"] == 0
    _remove(client, t, _tom(db).id)
    r = send()
    assert r["created"] == 1
    assert _join(client, r["results"][0]["invitation"]["code"]).status_code == 201


def test_migration_0027_cancels_only_removed_members_invitations():
    path, env = _db()
    try:
        _check_migration(env)
    finally:
        os.unlink(path)


def _check_migration(env):
    _alembic(env, "upgrade", "20261224_0026_share_snapshots_mfa_backup")
    engine = sa.create_engine(env["SD_DATABASE_URL"])
    user = ("INSERT INTO users (id,email,password_hash,first_name,last_name,delegue_status,delegue_role,role,"
            "token_version,account_type,organization_id,is_active) VALUES ({},'{}','x','A','A','titulaire','membre',"
            "'member',0,'delegation',{},{})")
    inv = ("INSERT INTO invitations (id,code_hash,email,first_name,last_name,delegue_status,delegue_role,is_used,"
           "created_by_id,organization_id,account_type) VALUES ({},'h','{}','A','A','titulaire','membre',0,1,{},'delegation')")
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO organizations (id,name,slug,employee_count) VALUES (1,'O','o',50),(2,'P','p',50)")
        c.exec_driver_sql(user.format(1, "actif@x.lu", 1, 1))
        c.exec_driver_sql(user.format(2, "retire@x.lu", 1, 0))
        for i, (email, org) in enumerate([("retire@x.lu", 1), ("retire@x.lu", 2), ("actif@x.lu", 1), ("neuf@x.lu", 1)], 1):
            c.exec_driver_sql(inv.format(i, email, org))
        for k in (1, 3):
            c.exec_driver_sql("INSERT INTO vault_keys (organization_id,invitation_id,wrapped_dek,nonce,kdf_salt,kdf_params,"
                              f"dek_version) VALUES (1,{k},x'00',x'00',x'00','{{}}',1)")
    _alembic(env, "upgrade", "head")
    with engine.connect() as c:
        assert [r[0] for r in c.exec_driver_sql("SELECT id FROM invitations WHERE is_used = 1")] == [1]
        assert [r[0] for r in c.exec_driver_sql("SELECT invitation_id FROM vault_keys")] == [3]
