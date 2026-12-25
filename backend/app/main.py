from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.security_middleware import reject_direct_access

from app.core.config import assert_secret_key_is_set, assert_instance_profile_valid, assert_test_mode_not_in_production
from app.core.database import init_db
from app.core.errors import install_error_handlers
from app.core.version import VERSION
from app.routes import auth, organization, meeting, time_entry, minute, vault, email, share, consultation, workforce_stat, annual_report, delegate_activity, notice, compliance, legal  # noqa: F401
from app.routes import permissions
from app.routes.updates import router as updates_router, allowed_router as updates_allowed_router

# Garde de sécurité : refuse SD_TEST_MODE si SD_PRODUCTION est actif.
assert_test_mode_not_in_production()

# Garde de sécurité : refuse le démarrage si SD_SECRET_KEY est absente,
# trop courte ou égale à une valeur d'exemple (jetons JWT forgeables).
assert_secret_key_is_set()

# Garde de profil : refuse le démarrage avec un profil d'instance invalide.
assert_instance_profile_valid()

app = FastAPI(
    title="Delegatum",
    description="Outil de gestion pour les délégations du personnel au Luxembourg",
    version=VERSION,
)

install_error_handlers(app)

# Security middleware : refuse les accès directs au backend (bypass nginx)
app.middleware("http")(reject_direct_access)

# CORS — allow the frontend dev server (and any explicit override).
# En production le front est servi par le MÊME nginx que l'API (même
# origine) → CORS inutile, aucune entrée à ajouter. Si un domaine séparé
# apparaît (ex. frontend hébergé ailleurs), lister l'origine dans
# SD_CORS_ORIGINS (séparées par des virgules) — et garder
# allow_credentials=True uniquement pour des origines de confiance
# (avec credentials, "*" est refusé par les navigateurs).
import os

_default_origins = ["http://localhost:5173", "http://localhost:3000"]
_cors_origins = [
    o.strip()
    for o in os.environ.get("SD_CORS_ORIGINS", ",".join(_default_origins)).split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routes
app.include_router(auth.router)
app.include_router(organization.router)
app.include_router(meeting.router)
app.include_router(time_entry.router)
app.include_router(minute.router)
app.include_router(vault.router)
app.include_router(vault.public_router)
app.include_router(email.router)
app.include_router(share.router)
app.include_router(consultation.router)
app.include_router(workforce_stat.router)
app.include_router(annual_report.router)
app.include_router(delegate_activity.router)
app.include_router(notice.router)
app.include_router(compliance.router)
app.include_router(legal.router)
app.include_router(updates_router)
app.include_router(updates_allowed_router)
app.include_router(permissions.router)


@app.on_event("startup")
def on_startup():
    init_db()
    # Boucle de vérification de mise à jour (optionnelle)
    try:
        import os
        from app.core.config import get_settings
        if get_settings().update_loop:
            from app.services.updates import _update_loop
            import threading
            threading.Thread(target=_update_loop, daemon=True).start()
    except Exception as e:  # noqa: BLE001
        print(f"[update-loop] démarrage ignoré : {e}")
    # Rappels de réunion dus (idempotent — ne duplique rien)
    try:
        from app.core.database import SessionLocal
        from app.services.email_service import scan_due_reminders
        import os
        db = SessionLocal()
        try:
            n = scan_due_reminders(db, base_url=os.environ.get("SD_BASE_URL", ""))
            if n:
                print(f"[email] {n} rappel(s) de réunion mis en file")
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        print(f"[email] scan rappels ignoré : {e}")
    # Rappels de consultation L.414-3 dus (idempotent — au plus 1/jour par consultation)
    try:
        import os
        from app.core.database import SessionLocal
        from app.services.email_service import scan_consultation_reminders
        db = SessionLocal()
        try:
            n = scan_consultation_reminders(db, base_url=os.environ.get("SD_BASE_URL", ""))
            if n:
                print(f"[email] {n} rappel(s) de consultation mis en file")
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        print(f"[email] scan consultations ignoré : {e}")

    # Rappels légaux (chantier D) — scan au démarrage uniquement (rattrapage
    # après redémarrage). Le planificateur récurrent vit dans le script
    # scripts/scan_reminders.py, exécuté par cron (voir son docstring) :
    # un thread in-process meurt au redémarrage sans rattrapage et se
    # duplique à chaque worker uvicorn.
    try:
        import os
        from app.core.database import SessionLocal
        from app.services.email_service import scan_compliance_reminders

        db = SessionLocal()
        try:
            n = scan_compliance_reminders(db, base_url=os.environ.get("SD_BASE_URL", ""))
            if n:
                print(f"[compliance-scan] {n} rappel(s) légal/aux mis en file")
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        print(f"[compliance-scan] démarrage ignoré : {e}")

    # Sceaux du registre sécurité/santé (L.414-14) — rattrapage après un
    # redémarrage : ne scelle QUE si des événements ne sont pas encore
    # scellés (idempotent ; le cron quotidien fait le passage régulier).
    try:
        import os
        from app.core.database import SessionLocal
        from app.services.register_chain import auto_seal_all

        db = SessionLocal()
        try:
            seals, mails = auto_seal_all(db, base_url=os.environ.get("SD_BASE_URL", ""))
            if seals:
                print(f"[register-seal] {seals} sceau(x) du registre créé(s), {mails} email(s) en file")
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        print(f"[register-seal] démarrage ignoré : {e}")


@app.get("/api/health")
def health():
    return {"status": "ok"}


# App de bureau (Delegatum Desktop) : le backend sert lui-même le front compilé
# quand SD_STATIC_DIR pointe le dossier du build Vite — sans effet en
# production web (nginx sert le front).
# ⚠️ Garder ce montage EN DERNIER : le mount « / » capture tout chemin non
# routé ; toute route définie APRÈS lui serait masquée (vécu : /api/health
# renvoyait 404 JSON une fois le mount placé au-dessus).
from app.core.spa import mount_spa

mount_spa(app, os.environ.get("SD_STATIC_DIR", ""))
