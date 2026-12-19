"""Contexto de tenant do pedido/tarefa em curso (camada 2 do isolamento — DATABASE_DESIGN.md §1.1).

- O middleware (HTMX) e a permissão de API definem o tenant activo no início de cada pedido.
- As tasks Celery definem-no a partir do `tenant_id` do payload.
- Fora de um pedido (shell, comandos de gestão) usa-se `tenant_context(...)` ou
  `QuerySet.unscoped()` de forma explícita.

O contexto é mantido numa variável local de thread/contexto (asgiref), pelo que
funciona em threads síncronas e em corrotinas.
"""
from contextlib import contextmanager
from typing import TYPE_CHECKING

from asgiref.local import Local

if TYPE_CHECKING:
    from .models import Tenant

_local = Local()


def set_tenant_context(tenant: "Tenant | None", membership: object | None = None) -> None:
    """Define o tenant e a membership activos. `tenant=None` significa «sem tenant»."""
    _local.tenant = tenant
    _local.membership = membership


def get_current_tenant() -> "Tenant | None":
    return getattr(_local, "tenant", None)


def get_current_membership() -> object | None:
    """Membership que justifica o acesso ao tenant activo (ou `None` em tasks e comandos)."""
    return getattr(_local, "membership", None)


def clear_tenant_context() -> None:
    _local.tenant = None
    _local.membership = None


@contextmanager
def tenant_context(tenant: "Tenant | None", membership: object | None = None):
    """Executa o bloco com o tenant indicado e repõe sempre o contexto anterior."""
    previous = (get_current_tenant(), get_current_membership())
    set_tenant_context(tenant, membership)
    try:
        yield
    finally:
        set_tenant_context(*previous)
