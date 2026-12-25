"""Changer son mot de passe ferme les autres sessions du compte."""
from tests.helpers import create_org, create_user, fetch_captcha


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _login(client, password="ancien-mdp", email="a@x.lu"):
    cid, ans = fetch_captcha(client)
    return client.post("/api/auth/login", json={
        "email": email, "password": password, "captcha_id": cid, "captcha_answer": ans})


def _change(client, token, old="ancien-mdp", new="nouveau-mdp"):
    return client.put("/api/auth/password", headers=_h(token), json={"old_password": old, "new_password": new})


def _me(client, token):
    return client.get("/api/auth/me", headers=_h(token)).status_code


def _accounts(db):
    org = create_org(db)
    create_user(db, "a@x.lu", "ancien-mdp", org.id)
    create_user(db, "b@x.lu", "ancien-mdp", org.id)


def test_other_sessions_are_closed_and_the_caller_stays_logged_in(client, db):
    _accounts(db)
    here, elsewhere = (_login(client).json()["access_token"] for _ in range(2))
    colleague = _login(client, email="b@x.lu").json()["access_token"]

    r = _change(client, here)
    assert r.status_code == 200
    assert _me(client, elsewhere) == _me(client, here) == 401
    assert _me(client, r.json()["access_token"]) == 200
    assert _me(client, colleague) == 200
    assert _login(client).status_code == 401
    assert _login(client, "nouveau-mdp").status_code == 200


def test_refused_change_closes_nothing(client, db):
    _accounts(db)
    token = _login(client).json()["access_token"]
    assert _change(client, token, old="faux").status_code == 401
    assert _change(client, token, new="court").status_code == 400
    assert client.put("/api/auth/password", headers=_h(token),
                      json={"old_password": 1, "new_password": ["x"]}).status_code == 400
    assert _me(client, token) == 200


def test_old_password_cannot_be_guessed_from_an_open_session(client, db):
    _accounts(db)
    token = _login(client).json()["access_token"]
    for _ in range(10):
        assert _change(client, token, old="faux").status_code == 401
    assert _change(client, token).status_code == 429


def test_demo_reset_closes_sessions(client, db):
    from scripts import reset_demo
    org = create_org(db, name="Demo")
    create_user(db, "a@x.lu", "ancien-mdp", org.id)
    token = _login(client).json()["access_token"]
    assert reset_demo.main() == 0
    assert _me(client, token) == 401
    assert _login(client, reset_demo.DEMO_PASSWORD).status_code == 200
