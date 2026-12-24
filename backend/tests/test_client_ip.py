"""Adresse du client et limitation des tentatives de connexion."""

import re
from pathlib import Path

import pytest
from starlette.requests import Request

from app.core.ratelimit import client_ip
from tests.helpers import create_org, create_user, fetch_captcha

REPO = Path(__file__).resolve().parents[2]


def _request(peer, **headers):
    raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": (peer, 1234) if peer else None})


@pytest.mark.parametrize("peer, header, expected", [
    ("172.18.0.3", "203.0.113.7", "203.0.113.7"),       # nginx sur le réseau Docker
    ("172.18.0.3", '""', "172.18.0.3"),                 # valeur invalide : jamais une clé
    ("172.18.0.3", "", "172.18.0.3"),
    ("8.8.8.8", "203.0.113.7", "8.8.8.8"),              # pair public : en-tête ignoré
    ("172.18.0.3", "2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
    ("172.18.0.3", "::ffff:203.0.113.7", "203.0.113.7"),
])
def test_client_ip(peer, header, expected):
    assert client_ip(_request(peer, x_real_client_ip=header)) == expected


def test_client_ip_ignores_forwarded_for():
    assert client_ip(_request("172.18.0.3", x_forwarded_for="9.9.9.9")) == "172.18.0.3"


def _login(client, ip, email="u@x.lu", password="faux-mot-de-passe"):
    cid, ans = fetch_captcha(client)
    return client.post("/api/auth/login", headers={"X-Real-Client-IP": ip}, json={
        "email": email, "password": password, "captcha_id": cid, "captcha_answer": ans}).status_code


def test_one_address_does_not_block_the_others(client, db):
    create_user(db, "u@x.lu", "Passw0rd!x", create_org(db).id)
    assert [_login(client, "203.0.113.1", email="autre@x.lu") for _ in range(11)][-1] == 429
    assert _login(client, "203.0.113.2", password="Passw0rd!x") == 200


def test_successful_logins_do_not_use_up_the_quota(client, db):
    """Toute une délégation derrière la même adresse de bureau."""
    create_user(db, "u@x.lu", "Passw0rd!x", create_org(db).id)
    assert {_login(client, "203.0.113.1", password="Passw0rd!x") for _ in range(15)} == {200}


def test_distributed_attack_on_one_account_is_limited(client, db):
    org = create_org(db)
    create_user(db, "u@x.lu", "Passw0rd!x", org.id)
    create_user(db, "v@x.lu", "Passw0rd!x", org.id)
    codes = [_login(client, f"203.0.113.{i}") for i in range(31)]
    assert codes[:30] == [401] * 30 and codes[30] == 429
    assert _login(client, "198.51.100.1", email="v@x.lu", password="Passw0rd!x") == 200


def test_nginx_always_sends_the_client_address():
    conf = (REPO / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "proxy_set_header X-Real-Client-IP $sd_client_ip;" in conf
    assert re.search(r"map .*\$sd_client_ip \{\s*default \$remote_addr;", conf)
    compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert "customrequestheaders" not in compose.lower()
