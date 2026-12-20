"""Sinais internos do módulo WhatsApp (consumidos por automações na Sprint 07+)."""

from django.dispatch import Signal

# Enviado quando uma mensagem recebida é registada.
# kwargs: tenant_id, conversation_id, message_id
message_received = Signal()
