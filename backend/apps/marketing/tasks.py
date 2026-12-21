"""Tasks Celery de campanhas, sempre com tenant_id no payload."""

import logging

from celery import shared_task
from django.utils import timezone

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant
from apps.tenants.tasks import TenantTask

from . import services
from .models import Campaign

logger = logging.getLogger(__name__)


@shared_task(name="campaigns.dispatch_campaign", base=TenantTask, bind=True, max_retries=3)
def dispatch_campaign(self, *, tenant_id, campaign_id):
    tenant = Tenant._default_manager.get(pk=tenant_id)
    with tenant_context(tenant):
        campaign = Campaign.objects.filter(pk=campaign_id).first()
        if campaign is None:
            return {"status": "missing", "campaign_id": campaign_id}
        if campaign.status == Campaign.Status.CANCELLED:
            return {"status": "cancelled", "campaign_id": campaign_id}
        try:
            result = services.send_campaign(tenant=tenant, campaign=campaign)
        except Exception as exc:
            logger.exception("Falha ao despachar campanha %s (tenant %s)", campaign_id, tenant_id)
            if not getattr(self.request, "is_eager", False) and self.request.retries < self.max_retries:
                raise self.retry(exc=exc, countdown=min(30 * (2**self.request.retries), 300)) from exc
            return {"status": "failed", "campaign_id": campaign_id, "error": str(exc)[:255]}
        return {"status": campaign.status, "campaign_id": campaign_id, **result}


@shared_task(name="campaigns.scan_scheduled")
def scan_scheduled_campaigns():
    """Recolhe campanhas vencidas; evita depender de tarefas ETA volateis."""
    scheduled = 0
    for tenant in Tenant._default_manager.filter(status=Tenant.Status.ACTIVE):
        with tenant_context(tenant):
            ids = list(
                Campaign.objects.filter(
                    status=Campaign.Status.SCHEDULED,
                    scheduled_at__lte=timezone.now(),
                ).values_list("pk", flat=True)
            )
            for campaign_id in ids:
                dispatch_campaign.delay(tenant_id=tenant.pk, campaign_id=campaign_id)
                scheduled += 1
    return {"scheduled": scheduled}

