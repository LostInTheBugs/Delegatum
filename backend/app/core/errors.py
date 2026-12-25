"""Réponses aux saisies que l'application ne peut pas traiter.

Une saisie refusée donne une erreur 4xx lisible, jamais une erreur 500.
"""
import json

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DataError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response


class _AsciiJSONResponse(JSONResponse):
    """JSON en ASCII : un caractère Unicode isolé (« \\ud800 ») cité dans un
    message d'erreur ne peut pas être encodé en UTF-8."""

    def render(self, content) -> bytes:
        return json.dumps(content, separators=(",", ":")).encode("ascii")


async def _http_error(_: Request, exc: StarletteHTTPException) -> Response:
    if exc.status_code in (204, 304):
        return Response(status_code=exc.status_code, headers=exc.headers)
    return _AsciiJSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


async def _validation_error(_: Request, exc: RequestValidationError) -> Response:
    # La saisie n'est pas renvoyée : elle peut contenir un mot de passe.
    # `detail` est un texte, comme pour les autres erreurs : l'interface l'affiche.
    errors = [{"type": e["type"], "loc": e["loc"], "msg": e["msg"].removeprefix("Value error, ")} for e in exc.errors()]
    first = errors[0]
    field = ".".join(str(part) for part in first["loc"][1:] if first["type"] != "json_invalid")
    detail = f"Saisie invalide ({field}) : {first['msg']}" if field else f"Saisie invalide : {first['msg']}"
    return _AsciiJSONResponse({"detail": detail, "errors": jsonable_encoder(errors)}, status_code=422)


async def _unstorable_value(_: Request, exc: Exception) -> Response:
    print(f"[saisie] valeur refusée par la base : {type(exc).__name__}")
    return _AsciiJSONResponse(
        {"detail": "Une valeur est trop grande ou contient un caractère non pris en charge"}, status_code=422,
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    # Nombre ou texte que la base ne peut pas enregistrer (SQLite, PostgreSQL)
    for error in (OverflowError, UnicodeEncodeError, DataError):
        app.add_exception_handler(error, _unstorable_value)
