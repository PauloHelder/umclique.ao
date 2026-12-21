"""Limite de tentativas de login falhadas (PRD 5.2 — rate limiting).

Contador por IP + email, guardado na cache (Redis). Se a cache estiver indisponível o
login não é bloqueado (falha aberta, com aviso no log).
"""
import hashlib
import logging

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


def get_client_ip(request) -> str:
    """IP do cliente, tendo em conta proxies de frente (`NUM_PROXIES`)."""
    ip = request.META.get("REMOTE_ADDR", "")
    num_proxies = settings.NUM_PROXIES
    if not num_proxies:
        return ip
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    addresses = [address.strip() for address in forwarded.split(",") if address.strip()]
    if not addresses:
        return ip
    return addresses[-min(num_proxies, len(addresses))]


def _cache_key(request, email: str) -> str:
    # O email entra apenas em hash: chaves curtas, válidas e sem dados pessoais na cache.
    fingerprint = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    return f"login-throttle:{get_client_ip(request)}:{fingerprint}"


def _count(request, email: str) -> int:
    try:
        return cache.get(_cache_key(request, email), 0) or 0
    except Exception:
        logger.warning("Login throttle: cache indisponível", exc_info=True)
        return 0


def is_login_blocked(request, email: str) -> bool:
    return _count(request, email) >= settings.LOGIN_THROTTLE_ATTEMPTS


def record_login_failure(request, email: str) -> None:
    key = _cache_key(request, email)
    try:
        cache.add(key, 0, timeout=settings.LOGIN_THROTTLE_WINDOW_SECONDS)
        cache.incr(key)
    except Exception:
        logger.warning("Login throttle: não foi possível registar a falha", exc_info=True)


def reset_login_failures(request, email: str) -> None:
    try:
        cache.delete(_cache_key(request, email))
    except Exception:
        logger.warning("Login throttle: não foi possível limpar o contador", exc_info=True)


# --- Registo (rate limiting por IP — PRD 5.2) ---


def _signup_key(request) -> str:
    return f"signup-throttle:{get_client_ip(request)}"


def is_signup_blocked(request) -> bool:
    """Bloqueia o registo abusivo a partir do mesmo IP dentro da janela definida."""
    try:
        count = cache.get(_signup_key(request), 0) or 0
    except Exception:
        logger.warning("Signup throttle: cache indisponível", exc_info=True)
        return False
    return count >= settings.SIGNUP_THROTTLE_ATTEMPTS


def record_signup(request) -> None:
    try:
        cache.add(_signup_key(request), 0, timeout=settings.SIGNUP_THROTTLE_WINDOW_SECONDS)
        cache.incr(_signup_key(request))
    except Exception:
        logger.warning("Signup throttle: não foi possível registar o registo", exc_info=True)
