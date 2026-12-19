"""Erros do isolamento multi-tenant.

Todos indicam um defeito de programação (aceder a dados sem tenant conhecido
ou misturar entidades de tenants diferentes) — nunca input do utilizador.
"""


class TenantError(Exception):
    """Base dos erros de isolamento multi-tenant."""


class TenantContextMissing(TenantError):
    """Um queryset com âmbito de tenant foi avaliado sem tenant activo no contexto."""


class TenantMissing(TenantError):
    """Tentativa de guardar uma entidade organizacional sem tenant."""


class TenantMismatch(TenantError):
    """Tentativa de escrever numa organização de outro tenant ou de ligar entidades de tenants diferentes."""
