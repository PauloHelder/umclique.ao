"""Contrato comum dos provedores de WhatsApp (PRD Módulo 04).

Inbox, contactos e automações acedem sempre a esta interface — nunca a um SDK ou API
específica de um provedor.
"""

import hashlib
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime


class ProviderError(Exception):
    """Erro devolvido pelo provedor ou falha de comunicação."""

    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        code: str = "",
        retryable: bool = False,
    ):
        super().__init__(message)
        self.message = message
        self.http_status = http_status
        self.code = str(code or "")
        self.retryable = retryable


class ProviderRequestError(ProviderError):
    """Pedido ao provedor falhou (HTTP, rede ou resposta inválida)."""


class ProviderUnsupportedError(ProviderError):
    """Operação não suportada por este provedor (ex.: templates na Evolution API)."""

    def __init__(self, message: str, *, code: str = "provider_unsupported"):
        super().__init__(message, code=code, retryable=False)


@dataclass(frozen=True)
class OutboundMessage:
    to: str
    message_type: str = "text"
    body: str = ""
    media_url: str = ""
    media_meta: dict = field(default_factory=dict)
    template_name: str = ""
    template_language: str = ""
    template_variables: dict | list = field(default_factory=dict)


@dataclass(frozen=True)
class SendResult:
    provider_message_id: str
    status: str = "sent"
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class InboundMessage:
    provider_message_id: str
    from_phone: str
    profile_name: str = ""
    message_type: str = "text"
    body: str = ""
    media_url: str = ""
    media_meta: dict = field(default_factory=dict)
    timestamp: datetime | None = None
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class StatusUpdate:
    provider_message_id: str
    status: str
    timestamp: datetime | None = None
    error_code: str = ""
    error_message: str = ""


@dataclass(frozen=True)
class AccountUpdate:
    phone_number_id: str = ""
    quality_rating: str | None = None
    messaging_limit_tier: int | None = None
    status: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class TemplateUpdate:
    meta_template_id: str = ""
    name: str = ""
    language: str = ""
    status: str = ""
    rejected_reason: str = ""


@dataclass(frozen=True)
class TemplateData:
    meta_template_id: str
    name: str
    language: str
    category: str
    status: str
    body: str = ""
    header: str = ""
    footer: str = ""
    variables: list = field(default_factory=list)
    rejected_reason: str = ""


@dataclass(frozen=True)
class AccountSyncResult:
    status: str = "connected"
    display_phone: str = ""
    business_name: str = ""
    quality_rating: str | None = None
    messaging_limit_tier: int | None = None


@dataclass
class ParsedWebhook:
    event_type: str = "unknown"
    messages: list[InboundMessage] = field(default_factory=list)
    statuses: list[StatusUpdate] = field(default_factory=list)
    account_update: AccountUpdate | None = None
    template_updates: list[TemplateUpdate] = field(default_factory=list)
    event_id: str = ""

    @property
    def is_empty(self) -> bool:
        return not (self.messages or self.statuses or self.account_update or self.template_updates)


class WhatsAppProvider(ABC):
    """Interface única dos provedores (Meta Cloud API e Evolution API)."""

    key: str = ""

    @abstractmethod
    def send_message(
        self, account, message: OutboundMessage, *, timeout: int | None = None
    ) -> SendResult:
        """Envia uma mensagem pela API do provedor."""

    @abstractmethod
    def process_webhook(self, payload: dict) -> ParsedWebhook:
        """Normaliza um payload de webhook para o modelo interno."""

    def receive_webhook(self, payload: dict) -> ParsedWebhook:
        """Alias de `process_webhook` (PRD Módulo 04: interface comum)."""
        return self.process_webhook(payload)

    @abstractmethod
    def verify_webhook(self, *, raw_body: bytes, headers, query, account=None) -> bool:
        """Valida assinatura/token do webhook. Nunca aceitar sem validação."""

    @abstractmethod
    def account_lookup(self, payload: dict) -> dict:
        """Identificadores do payload para resolver a conta/canal destinatário."""

    @abstractmethod
    def sync_status(self, account) -> AccountSyncResult:
        """Consulta o estado da ligação e qualidade do número."""

    @abstractmethod
    def list_templates(self, account) -> list[TemplateData]:
        """Lista templates aprovados (só Meta; Evolution levanta erro)."""


def header_value(headers, name: str) -> str:
    """Lê um cabeçalho de `request.headers` (Django) ou de um dict simples."""
    if not headers:
        return ""
    try:
        value = headers.get(name)
    except AttributeError:
        value = None
    if value:
        return str(value)
    wanted = name.lower()
    items = headers.items() if hasattr(headers, "items") else []
    for key, candidate in items:
        if str(key).lower() == wanted:
            return str(candidate or "")
    return ""


def parse_timestamp(value) -> datetime | None:
    """Converte timestamps Unix (s/ms) ou ISO-8601 em `datetime` com timezone UTC."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
            number = float(value)
            if number > 10_000_000_000:  # milissegundos
                number /= 1000
            return datetime.fromtimestamp(number, tz=UTC)
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def extract_variables(*texts: str) -> list[dict]:
    """Detecta placeholders `{{1}}`, `{{2}}` e devolve a lista de variáveis do template."""
    indexes: set[int] = set()
    for text in texts:
        for match in re.finditer(r"\{\{\s*(\d+)\s*\}\}", text or ""):
            indexes.add(int(match.group(1)))
    return [{"index": index} for index in sorted(indexes)]


def compute_event_id(candidates: list[str], payload: dict) -> str:
    """Idempotência: id estável do evento (id explícito ou hash do payload canónico)."""
    unique = list(dict.fromkeys(candidate for candidate in candidates if candidate))
    if len(unique) == 1:
        return unique[0][:80]
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"batch:{digest}"[:80]


def event_type_for(parsed: ParsedWebhook) -> str:
    if parsed.messages:
        return "messages"
    if parsed.statuses:
        return "statuses"
    if parsed.template_updates:
        return "template"
    if parsed.account_update:
        return "account"
    return "unknown"
