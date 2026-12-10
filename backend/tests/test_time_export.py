"""Tests for time tracking CRUD and CSV export."""

import csv
import io


def test_create_list_delete(client, org_with_users, db):
    t = org_with_users
    h = {"Authorization": f"Bearer {t['sophie_token']}"}

    r = client.post("/api/time", headers=h, json={
        "date": "2026-08-10",
        "hours": 3.5,
        "category": "reunion",
        "description": "Réunion avec la direction",
    })
    assert r.status_code == 201, r.json()
    entry = r.json()
    assert entry["hours"] == 3.5

    r = client.get("/api/time?month=2026-08", headers=h)
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = client.delete(f"/api/time/{entry['id']}", headers=h)
    assert r.status_code == 204


def test_export_member_only_own(client, org_with_users):
    """Un membre n'exporte que ses propres heures (pas celles des autres)."""
    t = org_with_users
    h_s = {"Authorization": f"Bearer {t['sophie_token']}"}
    h_t = {"Authorization": f"Bearer {t['tom_token']}"}

    client.post("/api/time", headers=h_s, json={
        "date": "2026-08-10", "hours": 3.5, "category": "reunion", "description": "De Sophie",
    })
    client.post("/api/time", headers=h_t, json={
        "date": "2026-08-11", "hours": 2.0, "category": "administratif", "description": "De Tom",
    })

    # Tom (membre simple) : seulement SA ligne, pas de colonne Member
    r = client.get("/api/time/export?month=2026-08", headers=h_t)
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    lines = r.text.lstrip("\ufeff").splitlines()
    assert lines[0] == "Date,Hours,Category,Description"
    assert len(lines) == 2  # header + 1 ligne
    assert "De Tom" in lines[1]
    assert "De Sophie" not in r.text


def test_export_bureau_all_members(client, org_with_users):
    """Le bureau exporte toutes les heures de la délégation avec le membre."""
    t = org_with_users
    h_s = {"Authorization": f"Bearer {t['sophie_token']}"}
    h_t = {"Authorization": f"Bearer {t['tom_token']}"}

    client.post("/api/time", headers=h_s, json={
        "date": "2026-08-10", "hours": 3.5, "category": "reunion", "description": "De Sophie",
    })
    client.post("/api/time", headers=h_t, json={
        "date": "2026-08-11", "hours": 2.0, "category": "administratif", "description": "De Tom",
    })

    r = client.get("/api/time/export?month=2026-08", headers=h_s)
    assert r.status_code == 200
    lines = r.text.lstrip("\ufeff").splitlines()
    assert lines[0] == "Member,Email,Date,Hours,Category,Description"
    assert len(lines) == 3  # header + 2 lignes
    assert "De Sophie" in r.text and "De Tom" in r.text
    # Parse CSV valide
    reader = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert len(reader) == 3
    assert reader[1][0] != ""  # colonne Member remplie


def test_export_bad_month_422(client, org_with_users):
    t = org_with_users
    h = {"Authorization": f"Bearer {t['sophie_token']}"}
    r = client.get("/api/time/export?month=2026-13", headers=h)
    assert r.status_code == 422


def test_summary_uses_collective_legal_credit(client, org_with_users):
    """Art. L.415-5 : le crédit est collectif (délégation), pas un forfait de 20 h par délégué.

    TestPV : 120 salariés → 40 × 120 / 500 = 9,6 → 10 h/semaine.
    Août (31 jours) → 10 × 31 / 7 = 44,29 → 44,5 h (arrondi à la demi-heure).
    """
    t = org_with_users
    h_s = {"Authorization": f"Bearer {t['sophie_token']}"}
    h_t = {"Authorization": f"Bearer {t['tom_token']}"}
    h_o = {"Authorization": f"Bearer {t['other_token']}"}
    client.post("/api/time", headers=h_s, json={"date": "2026-08-10", "hours": 3.5, "category": "reunion"})
    client.post("/api/time", headers=h_t, json={"date": "2026-08-11", "hours": 2.0, "category": "autre"})
    # Une autre organisation ne doit pas consommer le crédit de TestPV
    client.post("/api/time", headers=h_o, json={"date": "2026-08-12", "hours": 7.0, "category": "autre"})

    d = client.get("/api/time/summary?month=2026-08", headers=h_t).json()
    assert d["weekly_credit_hours"] == 10
    assert d["credit_hours"] == 44.5
    assert d["total_hours"] == 2.0
    assert d["delegation_hours"] == 5.5
    assert d["remaining"] == 39.0


def test_monthly_credit_from_weekly():
    from app.routes.time_entry import monthly_credit_from_weekly
    assert monthly_credit_from_weekly(None, 30) is None  # délégués libérés
    assert monthly_credit_from_weekly(7, 28) == 28.0
    assert monthly_credit_from_weekly(10, 30) == 43.0  # 42,86 → 43
