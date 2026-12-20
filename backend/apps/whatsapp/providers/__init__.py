"""Interface comum e fábrica de provedores WhatsApp (PRD Módulo 04)."""

from .base import (
    AccountSyncResult,
    AccountUpdate,
    InboundMessage,
    OutboundMessage,
    ParsedWebhook,
    ProviderError,
    ProviderRequestError,
    ProviderUnsupportedError,
    SendResult,
    StatusUpdate,
    TemplateData,
    TemplateUpdate,
    WhatsAppProvider,
)
from .evolution import EvolutionProvider
from .meta import MetaCloudProvider

__all__ = [
    "AccountSyncResult",
    "AccountUpdate",
    "EvolutionProvider",
    "InboundMessage",
    "MetaCloudProvider",
    "OutboundMessage",
    "ParsedWebhook",
    "ProviderError",
    "ProviderRequestError",
    "ProviderUnsupportedError",
    "SendResult",
    "StatusUpdate",
    "TemplateData",
    "TemplateUpdate",
    "WhatsAppProvider",
    "get_provider",
]

_BY_KEY = {
    "meta_cloud": MetaCloudProvider,
    "meta_whatsapp": MetaCloudProvider,
    "evolution_api": EvolutionProvider,
}


def get_provider(account_or_key) -> WhatsAppProvider:
    """Devolve o adaptador do provedor da conta (ou da chave guardada no evento)."""
    key = getattr(account_or_key, "provider", account_or_key)
    provider_class = _BY_KEY.get(str(key))
    if provider_class is None:
        raise ProviderUnsupportedError(f"Provedor WhatsApp não suportado: {key}.")
    return provider_class()
