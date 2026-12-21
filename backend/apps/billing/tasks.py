"""Ciclo automatico de subscricoes (trial, renovacao e incumprimento)."""

from celery import shared_task

from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant

from . import services


@shared_task(name="billing.renew_subscriptions")
def renew_subscriptions():
    totals = {"alerts": 0, "past_due": 0, "suspended": 0, "cancelled": 0, "invoices": 0}
    tenants = Tenant._default_manager.filter(
        status__in=[Tenant.Status.ACTIVE, Tenant.Status.SUSPENDED]
    )
    for tenant in tenants:
        with tenant_context(tenant):
            result = services.process_subscription_lifecycle(tenant=tenant)
        for key in totals:
            totals[key] += result.get(key, 0)
    return totals

