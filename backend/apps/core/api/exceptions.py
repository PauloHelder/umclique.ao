"""Respostas de erro num envelope único (API_SPECIFICATION.md §1.3):

    {"error": {"code": "validation_error", "message": "...", "details": {}}}
"""
import json
import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)

CODE_BY_STATUS = {
    status.HTTP_400_BAD_REQUEST: "validation_error",
    status.HTTP_401_UNAUTHORIZED: "not_authenticated",
    status.HTTP_403_FORBIDDEN: "permission_denied",
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
    status.HTTP_406_NOT_ACCEPTABLE: "not_acceptable",
    status.HTTP_409_CONFLICT: "duplicate",
    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: "unsupported_media_type",
    status.HTTP_429_TOO_MANY_REQUESTS: "rate_limited",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "internal_error",
}


def error_body(code: str, message: str, details=None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def _has_code(detail, code: str) -> bool:
    if isinstance(detail, dict):
        return any(_has_code(value, code) for value in detail.values())
    if isinstance(detail, (list, tuple)):
        return any(_has_code(item, code) for item in detail)
    return getattr(detail, "code", None) == code


def _jsonable(detail):
    """Converte ErrorDetail (lista/dict/aninhado) em estrutura JSON simples."""
    return json.loads(json.dumps(detail, default=str))


def error_envelope_handler(exc, context):
    response = drf_exception_handler(exc, context)

    if response is None:
        if isinstance(exc, DjangoPermissionDenied):
            return Response(error_body("permission_denied", "Não tem permissão para esta acção."), status=403)
        # Erro não tratado pelo DRF: nunca expor detalhes; registar e devolver 500 genérico.
        # Inclui os erros de isolamento (tenant em falta/inconsistente) — defeito de programação.
        logger.exception("Erro interno não tratado na API: %s", exc, exc_info=exc)
        return Response(error_body("internal_error", "Erro interno."), status=500)

    status_code = response.status_code
    code = CODE_BY_STATUS.get(status_code, "error")
    message = ""
    details = {}

    if isinstance(exc, exceptions.ValidationError):
        if _has_code(exc.detail, "unique"):
            status_code, code = status.HTTP_409_CONFLICT, "duplicate"
            message = "Já existe um registo com estes dados."
        else:
            code = "validation_error"
            message = "Dados inválidos."
        details = _jsonable(exc.detail)
    elif isinstance(exc, exceptions.NotAuthenticated):
        code, message = "not_authenticated", "Autenticação obrigatória."
    elif isinstance(exc, exceptions.AuthenticationFailed):
        code, message = "not_authenticated", "Credenciais inválidas."
    elif isinstance(exc, exceptions.PermissionDenied):
        # Permissões de aplicação podem definir o seu próprio código (ex.: `tenant_mismatch`).
        if getattr(exc.detail, "code", None) in ("tenant_mismatch", "entitlement_exceeded"):
            code = exc.detail.code
        message = "Não tem permissão para esta acção."
    elif isinstance(exc, exceptions.Throttled):
        code, message = "rate_limited", "Limite de pedidos atingido. Tente mais tarde."
    elif isinstance(exc, exceptions.NotFound):
        code, message = "not_found", "Recurso não encontrado."

    response.data = error_body(code, message, details)
    response.status_code = status_code
    return response
