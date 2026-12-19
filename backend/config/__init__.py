"""umclique — inicialização do pacote de configuração.

Importa a aplicação Celery para que `@shared_task` e o comando
`celery -A config ...` a encontrem sempre.
"""
from .celery import app as celery_app

__all__ = ("celery_app",)
