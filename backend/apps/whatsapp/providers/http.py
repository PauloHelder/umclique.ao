"""Cliente HTTP mínimo (stdlib) para os provedores WhatsApp.

Centraliza timeout, cabeçalhos, JSON e mapeamento de erros. Nunca inclui tokens em
mensagens de erro nem em logs.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

from .base import ProviderRequestError

# User-Agent explícito: por omissão o urllib envia `Python-urllib/x.y`, que o
# Cloudflare bloqueia com HTTP 403 (error1010 "Access denied") em zonas com
# Browser Integrity Check ou regras contra bots. Um UA próprio e identificável
# evita o bloqueio sem imitarmos um browser.
DEFAULT_USER_AGENT = "umclique/1.0 (+https://app.bomclique.com)"


class HttpResponseData:
    def __init__(self, status_code: int, data, text: str = ""):
        self.status_code = status_code
        self.data = data
        self.text = text

    def json(self):
        return self.data


def _parse_json(text: str):
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _provider_error(status_code: int, data, text: str) -> ProviderRequestError:
    message = ""
    code = ""
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or "")
            code = str(err.get("code") or err.get("type") or "")
        elif err:
            message = str(err)
        message = message or str(data.get("message") or "")
        code = code or str(data.get("code") or "")
    if not message:
        message = (text or "").strip()[:200] or f"Erro HTTP {status_code} do provedor."
    return ProviderRequestError(
        message[:300],
        http_status=status_code,
        code=code,
        retryable=status_code in (408, 409, 425, 429) or status_code >= 500,
    )


def request_json(
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    json_body: dict | None = None,
    params: dict | None = None,
    timeout: int | None = None,
) -> HttpResponseData:
    """Executa um pedido HTTP e devolve `HttpResponseData`.

    Lança `ProviderRequestError` em falhas de rede/HTTP, com `retryable` correcto.
    """
    timeout = timeout or getattr(settings, "WHATSAPP_HTTP_TIMEOUT", 10)
    if params:
        filtered = {key: value for key, value in params.items() if value is not None}
        if filtered:
            separator = "&" if "?" in url else "?"
            url = f"{url}{separator}{urllib.parse.urlencode(filtered)}"
    request_headers = {
        "Accept": "application/json",
        "User-Agent": DEFAULT_USER_AGENT,
        **(headers or {}),
    }
    body = None
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=body, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", errors="replace")
            return HttpResponseData(response.status, _parse_json(text), text)
    except urllib.error.HTTPError as exc:
        try:
            text = exc.read().decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - corpo de erro ilegível não pode mascarar o HTTP
            text = ""
        raise _provider_error(exc.code, _parse_json(text), text) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ProviderRequestError(
            "Falha de comunicação com o provedor WhatsApp.",
            code="network_error",
            retryable=True,
        ) from None
