"""Isolamento por queryset — camada 1 do multi-tenant (DATABASE_DESIGN.md §1.1).

Regras:

- Com tenant activo no contexto, toda a consulta é filtrada por `tenant`.
- Sem tenant activo, avaliar um queryset com âmbito levanta `TenantContextMissing`
  (negar por defeito): o acesso deliberado a todos os tenants é explícito via
  `Model.objects.unscoped()`, que ignora o tenant do contexto.
- Escritas nunca mudam um registo de tenant nem ligam entidades de tenants
  diferentes (`TenantMismatch`).

O filtro é aplicado no momento de executar a consulta (e não ao criar o queryset), usando
o tenant activo nesse momento. `update()`, `delete()` e `bulk_create()` trocam a classe
do `Query` ou não passam pelo compiler, pelo que validam e filtram de forma explícita.
"""
from django.db import models
from django.db.models import sql

from .context import get_current_tenant
from .exceptions import TenantContextMissing


def _is_scoped(query) -> bool:
    return getattr(query, "tenant_scoped", True)


def _active_tenant(model, query):
    """Tenant a aplicar à consulta; levanta erro se a consulta tiver âmbito e não houver tenant."""
    tenant = get_current_tenant()
    if tenant is None and _is_scoped(query):
        raise TenantContextMissing(
            f"{model.__name__}: é preciso um tenant activo para aceder a dados organizacionais. "
            "Usa `tenant_context(...)`, o middleware do pedido ou `.unscoped()` de forma explícita."
        )
    return tenant if _is_scoped(query) else None


class TenantQuery(sql.Query):
    """Query com âmbito de tenant: filtra por tenant e recusa executar sem um."""

    def _apply_tenant_filter(self):
        tenant = _active_tenant(self.model, self)
        if tenant is not None and getattr(self, "tenant_filter_id", None) != tenant.pk:
            self.add_q(models.Q(tenant_id=tenant.pk))
            self.tenant_filter_id = tenant.pk

    def get_compiler(self, *args, **kwargs):
        self._apply_tenant_filter()
        return super().get_compiler(*args, **kwargs)

    def resolve_expression(self, *args, **kwargs):
        # Usado quando o queryset entra como subconsulta.
        self._apply_tenant_filter()
        return super().resolve_expression(*args, **kwargs)


def _as_tenant_query(query: sql.Query) -> TenantQuery:
    if isinstance(query, TenantQuery):
        return query
    tenant_query = TenantQuery(query.model)
    tenant_query.__dict__.update(query.__dict__)
    return tenant_query


class TenantQuerySet(models.QuerySet):
    def __init__(self, model=None, query=None, using=None, hints=None):
        super().__init__(model, query, using, hints)
        # O Django 5.2 constrói sempre um `sql.Query` base aqui; troca-se pelo que tem o
        # âmbito de tenant. Os clones seguintes (`_clone`) já preservam a classe.
        self._query = _as_tenant_query(self._query)

    def unscoped(self) -> "TenantQuerySet":
        """Remove o âmbito de tenant: consulta todos os tenants e não exige tenant activo.
        Uso reservado à plataforma, ao login e a comandos."""
        queryset = self._chain()
        queryset._query.tenant_scoped = False
        return queryset

    def _scoped_filter(self, **kwargs):
        """Filtro a aplicar antes de escritas que não passam pelo compiler."""
        tenant = _active_tenant(self.model, self.query)
        return self.filter(tenant_id=tenant.pk, **kwargs) if tenant is not None else self

    def create(self, **kwargs):
        _active_tenant(self.model, self.query)
        return super().create(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        _active_tenant(self.model, self.query)
        objs = list(objs)
        for obj in objs:
            obj._assert_tenant_write(check_relations=False)
        return super().bulk_create(objs, *args, **kwargs)

    def update(self, **kwargs):
        if {"tenant", "tenant_id"} & kwargs.keys():
            raise ValueError("Não é permitido mudar o tenant de um registo com update().")
        # `update()` troca a classe do Query (perde a guarda do compiler).
        return super(TenantQuerySet, self._scoped_filter()).update(**kwargs)

    def delete(self):
        # O colector usa gestores de base (sem filtro): filtrar antes de apagar.
        return super(TenantQuerySet, self._scoped_filter()).delete()


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    """Gestor por defeito das entidades organizacionais."""
