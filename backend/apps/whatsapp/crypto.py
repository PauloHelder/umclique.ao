"""Cifra de credenciais dos canais WhatsApp (DATABASE_DESIGN.md §5).

Tokens e segredos são guardados cifrados com Fernet (`WHATSAPP_ENCRYPTION_KEY`).
Em desenvolvimento/testes, se a variável não estiver definida, a chave é derivada de
`SECRET_KEY` com separação de domínio; em produção deve definir-se uma chave própria.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

PREFIX = "fernet:"


class CredentialError(Exception):
    """Credencial cifrada inválida ou chave de cifra errada."""


def _key() -> bytes:
    configured = getattr(settings, "WHATSAPP_ENCRYPTION_KEY", "") or ""
    if isinstance(configured, bytes):
        configured = configured.decode("ascii")
    if configured:
        raw = configured.encode("ascii")
        try:
            Fernet(raw)
        except (ValueError, TypeError) as exc:
            raise ImproperlyConfigured(
                "WHATSAPP_ENCRYPTION_KEY inválida: usa uma chave Fernet (32 bytes urlsafe base64)."
            ) from exc
        return raw
    digest = hashlib.sha256(
        b"umclique.whatsapp.credentials:" + settings.SECRET_KEY.encode("utf-8")
    ).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_value(plain: str) -> str:
    if not plain:
        return ""
    token = Fernet(_key()).encrypt(plain.encode("utf-8")).decode("ascii")
    return f"{PREFIX}{token}"


def decrypt_value(value: str) -> str:
    if not value:
        return ""
    if not value.startswith(PREFIX):
        raise CredentialError("Credencial cifrada inválida.")
    try:
        return Fernet(_key()).decrypt(value[len(PREFIX) :].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise CredentialError("Não foi possível decifrar a credencial.") from exc


def is_encrypted(value: str) -> bool:
    return bool(value) and value.startswith(PREFIX)
