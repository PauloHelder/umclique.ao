"""Tasks de uso transversal. Cada task recebe `tenant_id` no payload (regra global 14)."""
from celery import shared_task


@shared_task(name="core.ping")
def ping() -> str:
    """Verifica se o worker está vivo — usada pelo health check e pelos testes."""
    return "pong"
