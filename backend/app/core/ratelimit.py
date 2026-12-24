"""Rate limiting simple (fenêtre fixe, en mémoire).

Suffisant pour un worker unique (uvicorn par défaut). Le store est
volatile : un redémarrage du conteneur remet les compteurs à zéro.

Les clés sont typées par préfixe (login:, mfa:, join:, org:) + IP
client (posée par nginx), ou + compte visé (login-account:).
"""

import ipaddress
import time
from collections import defaultdict

from fastapi import HTTPException, Request

_windows: dict[str, list[float]] = defaultdict(list)
_sweep_counter = 0


def reset_rate_limits() -> None:
    """Vide le store (utilisé par les tests)."""
    _windows.clear()


def is_rate_limited(key: str, max_attempts: int, window_seconds: int = 900) -> bool:
    """Vrai si le seuil est atteint, sans compter de tentative."""
    now = time.time()
    return sum(1 for t in _windows.get(key, ()) if now - t < window_seconds) >= max_attempts


def refund_attempt(key: str) -> None:
    """Annule la dernière tentative comptée : une connexion réussie ne doit pas
    consommer le quota de collègues qui partagent la même adresse (bureau)."""
    if _windows.get(key):
        _windows[key].pop()


def clear_rate_limit(key: str) -> None:
    """Remet un compteur à zéro (ex. connexion réussie)."""
    _windows.pop(key, None)


def check_rate_limit(key: str, max_attempts: int, window_seconds: int = 900) -> None:
    """Compte une tentative ; HTTP 429 si le seuil est dépassé sur la fenêtre."""
    global _sweep_counter
    now = time.time()
    hits = [t for t in _windows[key] if now - t < window_seconds]
    if len(hits) >= max_attempts:
        raise HTTPException(
            status_code=429,
            detail="Trop de tentatives. Réessayez dans quelques minutes.",
        )
    hits.append(now)
    _windows[key] = hits

    # Purge périodique des clés mortes pour éviter la croissance mémoire
    _sweep_counter += 1
    if _sweep_counter >= 100:
        _sweep_counter = 0
        cutoff = now - 3600
        for k in [k for k, v in _windows.items() if not v or v[-1] < cutoff]:
            del _windows[k]


def _parse_ip(value: str | None):
    try:
        return ipaddress.ip_address((value or "").strip())
    except ValueError:
        return None


def client_ip(request: Request) -> str:
    """IP du client, pour compter les tentatives.

    En déploiement, nginx calcule l'adresse et l'écrit dans
    `X-Real-Client-IP` (voir frontend/nginx.conf). L'en-tête n'est cru que
    s'il vient d'un pair local ou privé (nginx, réseau Docker) et contient
    une adresse valide ; sinon on prend l'adresse de la connexion.

    IPv6 : un abonné dispose d'un /64 entier, on compte donc par /64.
    """
    host = request.client.host if request.client else None
    peer = _parse_ip(host)
    ip = peer
    if peer is None or peer.is_private or peer.is_loopback:
        ip = _parse_ip(request.headers.get("x-real-client-ip")) or peer
    if ip is None:
        return host or "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)
