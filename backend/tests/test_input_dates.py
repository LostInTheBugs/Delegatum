"""Dates et profil : saisies courantes qui provoquaient une erreur 500."""
import pytest

from app.models import User


def _h(t, who="sophie"):
    return {"Authorization": f"Bearer {t[who + '_token']}"}


def test_mandate_end_date_is_saved_and_shown(client, org_with_users):
    h = _h(org_with_users)
    r = client.put("/api/organization", headers=h, json={"mandate_end_date": "2029-03-31"})
    assert r.status_code == 200 and r.json()["mandate_end_date"] == "2029-03-31"
    # Tous les membres ouvrent encore l'application
    r = client.get("/api/dashboard", headers=_h(org_with_users, "tom"))
    assert r.status_code == 200 and r.json()["organization"]["mandate_end_date"] == "2029-03-31"
    assert client.get("/api/compliance/overview", headers=h).status_code == 200


@pytest.mark.parametrize("sent, stored", [
    ("2099-01-31", "2099-01-31T00:00:00"),
    ("2099-01-31T10:00:00.000Z", "2099-01-31T10:00:00"),
    ("2099-01-31T10:00:00+02:00", "2099-01-31T08:00:00"),  # converti en UTC
    (None, None),
])
def test_member_access_date(client, db, org_with_users, sent, stored):
    tom = db.query(User).filter(User.email == "tom@testpv.lu").one()
    r = client.put(f"/api/organization/members/{tom.id}/access", headers=_h(org_with_users),
                   json={"access_expires_at": sent})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert (tom.access_expires_at.isoformat() if tom.access_expires_at else None) == stored
    assert client.get("/api/auth/me", headers=_h(org_with_users, "tom")).status_code == 200


def test_past_access_date_closes_the_session_and_bad_date_changes_nothing(client, db, org_with_users):
    tom = db.query(User).filter(User.email == "tom@testpv.lu").one()
    url, h = f"/api/organization/members/{tom.id}/access", _h(org_with_users)
    for bad in ("", "demain"):
        assert client.put(url, headers=h, json={"access_expires_at": bad}).status_code == 422
    assert client.get("/api/auth/me", headers=_h(org_with_users, "tom")).status_code == 200
    assert client.put(url, headers=h, json={"access_expires_at": "2020-01-01"}).status_code == 200
    assert client.get("/api/auth/me", headers=_h(org_with_users, "tom")).status_code in (401, 403)


def test_profile_refuses_an_empty_name_or_a_bad_email(client, org_with_users):
    h = _h(org_with_users)
    for bad in ({"first_name": None}, {"last_name": " "}, {"email": "pas-un-email"}, {"email": None}):
        assert client.put("/api/auth/profile", headers=h, json=bad).status_code == 422, bad
    r = client.put("/api/auth/profile", headers=h, json={
        "first_name": " Sophie ", "last_name": "M", "email": "Sophie@testpv.lu", "avatar_url": None})
    assert r.status_code == 200 and (r.json()["first_name"], r.json()["email"]) == ("Sophie", "sophie@testpv.lu")


def test_validation_error_is_readable_and_never_echoes_the_input(client):
    r = client.post("/api/auth/login", json={"email": "pas-un-email", "password": "secret-saisi"})
    assert r.status_code == 422 and r.json()["detail"].startswith("Saisie invalide (email)")
    assert "secret-saisi" not in r.text
