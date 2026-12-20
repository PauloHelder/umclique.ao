"""Tasks Celery do modulo Knowledge Base & AI."""

import logging

from celery import shared_task

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant
from apps.tenants.tasks import TenantTask

from . import services
from .models import KnowledgeDocument

logger = logging.getLogger(__name__)


@shared_task(name="knowledge.process_document", base=TenantTask, bind=True, max_retries=3)
def process_document(self, *, tenant_id, document_id):
    tenant = Tenant._default_manager.get(pk=tenant_id)
    try:
        with tenant_context(tenant):
            document = KnowledgeDocument.objects.filter(pk=document_id).first()
            if document is None:
                return {"status": "missing", "document_id": document_id}
            result = services.process_document(tenant=tenant, document=document)
            return {"status": result.processing_status, "document_id": result.pk, "chunk_count": result.chunk_count}
    except Exception as exc:
        if not getattr(self.request, "is_eager", False) and self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=min(30 * (2 ** self.request.retries), 300)) from exc
        logger.exception("Falha ao processar documento %s (tenant %s)", document_id, tenant_id)
        return {"status": "failed", "document_id": document_id}
