"""Task base que resolve o tenant a partir do payload (camada 4 — DATABASE_DESIGN.md §1.1).

Uso — a task declara `tenant_id` como argumento nomeado obrigatório:

    @shared_task(base=TenantTask, bind=True)
    def minha_task(self, *, tenant_id, ...):
        ...

Com `tenant_id` no payload a task corre com esse tenant no contexto (as consultas ficam
filtradas e as escritas validadas). O argumento continua disponível dentro da task.
Uma task que o declare como obrigatório é recusada pelo Celery no `.delay()` se for
esquecido.

Tasks que não acedem a dados de tenant não precisam desta base.
"""
from celery import Task

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant


class TenantTask(Task):
    """Base das tasks que precisam de aceder a dados de um tenant."""

    def __call__(self, *args, **kwargs):
        tenant = None
        if kwargs.get("tenant_id") is not None:
            tenant = Tenant._default_manager.get(pk=kwargs["tenant_id"])
        with tenant_context(tenant):
            return super().__call__(*args, **kwargs)
