"""Isolation entre organisations sur TOUTES les routes de l'API (audit P0, v2026.12.002).

Principe :
1. L'organisation A (TestPV) reçoit au moins une ressource de chaque type,
   avec un marqueur unique dans ses textes.
2. L'administrateur-président de l'organisation B (OtherOrg, droits maximaux
   dans SA propre organisation) appelle :
   - chaque route qui prend un identifiant dans son chemin, avec les
     identifiants des ressources de A → jamais de 2xx, et la ressource de A
     reste intacte ;
   - chaque route GET sans paramètre → le marqueur de A n'apparaît jamais.
3. Toute nouvelle route à paramètre fait échouer le test tant qu'elle n'est
   pas ajoutée à PARAM_SOURCES (ou, si elle est publique par conception, à
   PUBLIC_BY_DESIGN) : la couverture reste exhaustive.
"""

import base64
from datetime import datetime, timedelta

import sqlalchemy as sa

from app.core.database import SessionLocal, engine
from app.main import app
from app.models import EmailConfig
from app.models.email import TransportMode

MARKER = "ZZ-ORG-A-ISOLATION-7f3c"

# Paramètre de chemin → requête SQL renvoyant les identifiants de l'organisation A (:org)
PARAM_SOURCES = {
    "user_id": "SELECT id FROM users WHERE organization_id = :org",
    "meeting_id": "SELECT id FROM meetings WHERE organization_id = :org",
    "entry_id": (
        "SELECT id FROM safety_register_entries WHERE organization_id = :org "
        "UNION SELECT t.id FROM time_entries t JOIN users u ON u.id = t.user_id WHERE u.organization_id = :org"
    ),
    "minute_id": "SELECT m.id FROM minutes m JOIN meetings mt ON mt.id = m.meeting_id WHERE mt.organization_id = :org",
    "invitation_id": "SELECT id FROM invitations WHERE organization_id = :org",
    "email_id": "SELECT id FROM email_outbox WHERE organization_id = :org",
    "consultation_id": "SELECT id FROM consultations WHERE organization_id = :org",
    "stat_id": "SELECT id FROM workforce_stats WHERE organization_id = :org",
    "activity_id": (
        "SELECT a.id FROM delegate_activities a JOIN users u ON u.id = a.user_id WHERE u.organization_id = :org"
    ),
    "post_id": "SELECT id FROM notice_posts WHERE organization_id = :org",
    "event_id": "SELECT id FROM compliance_events WHERE organization_id = :org",
}

# Routes publiques par conception (pas de donnée d'organisation derrière un id devinable)
PUBLIC_BY_DESIGN = {
    "/api/organizations/{slug}/public",  # page publique de contact
    "/api/share-links/{token}",  # lien de partage : le jeton aléatoire EST le secret
    "/api/share-links/{token}/content",
    "/api/share-links/{token}/revoke",
}

# GET sans paramètre volontairement non vérifiés (pas de données d'organisation)
GET_SKIP = {"/api/health", "/api/auth/captcha"}


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def _b64(s):
    return base64.b64encode(s.encode()).decode()


def _seed_org_a(client, t):
    hs, hm = _h(t["sophie_token"]), _h(t["marc_token"])
    org = t["org_id"]
    future = (datetime.now() + timedelta(days=10)).isoformat()

    r = client.post("/api/meetings", headers=hs, json={"title": f"Réunion {MARKER}", "date": future,
                                                      "location": MARKER, "direction_invited": True})
    assert r.status_code in (200, 201), r.text
    meeting_id = r.json()["id"]
    r = client.post(f"/api/meetings/{meeting_id}/minutes", headers=hs, json={"sections": [
        {"position": 0, "title": f"Point {MARKER}", "content": _b64(MARKER), "visibility": "interne"},
    ]})
    assert r.status_code in (200, 201), r.text
    assert client.post("/api/time", headers=hs, json={"date": "2026-08-10", "hours": 2, "category": "reunion",
                                                      "description": MARKER}).status_code == 201
    assert client.post("/api/notices", headers=hs, json={"title": MARKER, "body": MARKER}).status_code in (200, 201)
    assert client.post("/api/consultations", headers=hs, json={
        "title": MARKER, "category": "reglement_interieur", "description": MARKER}).status_code in (200, 201)
    assert client.post("/api/workforce-stats", headers=hs, json={
        "semester": "2026-1", "male_count": 60, "female_count": 55}).status_code in (200, 201)
    assert client.post("/api/compliance/events", headers=hm, json={
        "event_type": "plenary_assembly", "notes": MARKER}).status_code == 201
    assert client.post("/api/safety-register", headers=hm, json={
        "entry_date": "2026-09-01", "location": MARKER, "description": MARKER}).status_code == 200
    assert client.post("/api/invitations", headers=hs, json={
        "email": "iso@testpv.lu", "first_name": MARKER, "last_name": "Iso",
        "delegue_status": "employe", "delegue_role": "membre"}).status_code == 201

    with engine.begin() as c:
        marc_id = c.execute(sa.text("SELECT id FROM users WHERE email = 'marc@testpv.lu'")).scalar()
        c.execute(sa.text("UPDATE users SET is_delegue_securite_sante = 1 WHERE id = :i"), {"i": marc_id})
    r = client.post("/api/delegate-activities", headers=hm, json={
        "user_id": marc_id, "domain": "securite_sante", "category": "visite",
        "description": MARKER, "date": "2026-02-03T09:00:00"})
    assert r.status_code in (200, 201), r.text

    db = SessionLocal()
    db.add(EmailConfig(organization_id=org, enabled=True, transport_mode=TransportMode.eml,
                       from_name="Délégation", from_email="dp@testpv.lu"))
    db.commit()
    from app.services.email_service import queue_email
    queue_email(db, org, "register_seal", MARKER, "sophie@testpv.lu", "fr",
                {"recipient_name": MARKER, "sealed_at": "x", "event_count": 1, "head_hash": "0" * 64,
                 "head_short": "0" * 16, "tsa_note": "", "register_url": "", "base_url": ""})
    db.commit()
    db.close()


def _ids(param, org):
    with engine.connect() as c:
        return [r[0] for r in c.execute(sa.text(PARAM_SOURCES[param]), {"org": org})]


def _snapshot(org):
    """Nombre de lignes de A par table — une écriture croisée réussie le ferait varier."""
    out = {}
    with engine.connect() as c:
        for p in PARAM_SOURCES:
            out[p] = sorted(r[0] for r in c.execute(sa.text(PARAM_SOURCES[p]), {"org": org}))
        out["minutes_status"] = c.execute(sa.text("SELECT status FROM minutes")).fetchall()
        out["register_status"] = c.execute(sa.text("SELECT status FROM safety_register_entries")).fetchall()
    return out


def _routes():
    for r in app.routes:
        path = getattr(r, "path", "")
        methods = getattr(r, "methods", None) or set()
        if path.startswith("/api"):
            yield path, sorted(m for m in methods if m not in ("HEAD", "OPTIONS"))


def test_every_parametrised_route_is_covered():
    import re
    missing = []
    for path, _ in _routes():
        params = re.findall(r"{(\w+)}", path)
        if not params or path in PUBLIC_BY_DESIGN:
            continue
        missing += [f"{path} ({p})" for p in params if p not in PARAM_SOURCES]
    assert not missing, f"Routes sans test d'isolation : {missing}"


def test_other_org_cannot_reach_org_a_resources(client, org_with_users):
    import re
    t = org_with_users
    _seed_org_a(client, t)
    org = t["org_id"]
    for p in PARAM_SOURCES:
        assert _ids(p, org), f"aucune ressource de A pour {p} : le seed est incomplet"
    before = _snapshot(org)
    other = _h(t["other_token"])

    leaks = []
    for path, methods in _routes():
        params = re.findall(r"{(\w+)}", path)
        if not params or path in PUBLIC_BY_DESIGN:
            continue
        for rid in _ids(params[0], org):
            url = path.replace("{" + params[0] + "}", str(rid))
            for m in methods:
                body = {} if m in ("POST", "PUT", "PATCH") else None
                r = client.request(m, url, headers=other, json=body)
                if 200 <= r.status_code < 300:
                    leaks.append(f"{m} {url} → {r.status_code}")
                elif MARKER in r.text:
                    leaks.append(f"{m} {url} → {r.status_code} (marqueur dans l'erreur)")
    assert not leaks, "Accès inter-organisations :\n" + "\n".join(leaks)
    assert _snapshot(org) == before, "Une ressource de A a été modifiée par B"


def test_other_org_lists_never_show_org_a_data(client, org_with_users):
    t = org_with_users
    _seed_org_a(client, t)
    other = _h(t["other_token"])
    leaks = []
    for path, methods in _routes():
        if "{" in path or "GET" not in methods or path in GET_SKIP:
            continue
        r = client.get(path, headers=other)
        if MARKER in r.text:
            leaks.append(f"GET {path} → {r.status_code}")
    # Sanity : A voit bien ses propres données (le marqueur est détectable)
    assert MARKER in client.get("/api/notices", headers=_h(t["sophie_token"])).text
    assert not leaks, "Données de A visibles depuis B :\n" + "\n".join(leaks)
