"""Middleware : refuse les accès directs au backend en production.

En déploiement Docker (`SD_PRODUCTION=1`, posé par docker-compose.yml), le
backend n'est joignable que par nginx, qui ajoute toujours `X-Real-Client-IP`
(voir frontend/nginx.conf). Une requête sans cet en-tête contourne nginx,
donc la limitation des tentatives par adresse : 403.

Hors production (application de bureau, développement), il n'y a pas de
nginx : le contrôle ne s'applique pas.
"""

import os

from fastapi import Request
from fastapi.responses import JSONResponse


async def reject_direct_access(request: Request, call_next):
    """Bloque les accès directs au backend (contournement de nginx) en production."""
    if os.getenv("SD_PRODUCTION") != "1":
        return await call_next(request)

    # Le contrôle de santé du conteneur interroge le backend sans nginx.
    if not request.headers.get("x-real-client-ip") and request.scope["path"] != "/api/health":
        return JSONResponse(
            status_code=403,
            content={"detail": "Accès direct au backend refusé — passez par nginx"},
        )
    return await call_next(request)
