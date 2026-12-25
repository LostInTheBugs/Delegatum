"""Lecture des dates reçues de l'interface."""
from datetime import datetime, timezone

from fastapi import HTTPException


def parse_utc(value: str) -> datetime:
    """Date ISO, avec ou sans heure → UTC (sans fuseau indiqué : déjà en UTC). 422 si invalide."""
    try:
        parsed = datetime.fromisoformat(value.strip())
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise HTTPException(status_code=422, detail="Date invalide (attendu : AAAA-MM-JJ, avec ou sans heure)")
