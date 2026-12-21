from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.billing.models import Plan

PLANS = [
    {
        "name": "Starter",
        "slug": "starter",
        "description": "Plano inicial para pequenas equipas.",
        "price_monthly": Decimal("100000.00"),
        "price_annual": Decimal("1000000.00"),
        "trial_days": 14,
        "limits": {
            "users": 2,
            "channels": 1,
            "contacts": 5000,
            "conversations_monthly": 1000,
            "automations": 3,
            "ai_agents": 0,
            "ai_tokens": 0,
        },
        "features": {"whatsapp": True, "appointments": True, "marketing": True, "ai": False},
    },
    {
        "name": "Business",
        "slug": "business",
        "description": "Plano para equipas em crescimento.",
        "price_monthly": Decimal("200000.00"),
        "price_annual": Decimal("2000000.00"),
        "trial_days": 14,
        "limits": {
            "users": 5,
            "channels": 2,
            "contacts": 25000,
            "conversations_monthly": 5000,
            "automations": 20,
            "ai_agents": 2,
            "ai_tokens": 200000,
        },
        "features": {"whatsapp": True, "appointments": True, "marketing": True, "ai": True},
    },
    {
        "name": "Enterprise",
        "slug": "enterprise",
        "description": "Plano empresarial configurável.",
        "price_monthly": Decimal("350000.00"),
        "price_annual": Decimal("0.00"),
        "trial_days": 0,
        "limits": {
            "users": 20,
            "channels": 5,
            "contacts": 100000,
            "automations": 100,
            "ai_agents": 10,
            "ai_tokens": 1000000,
        },
        "features": {
            "appointments": True,
            "whatsapp": True,
            "marketing": True,
            "ai": True,
            "advanced_reports": True,
            "custom_integrations": True,
        },
    },
]


class Command(BaseCommand):
    help = "Cria os planos iniciais do produto sem sobrescrever configuracoes existentes."

    def handle(self, *args, **options):
        created_count = 0
        for values in PLANS:
            _, created = Plan.objects.get_or_create(
                slug=values["slug"],
                defaults={
                    **values,
                    "currency": "AOA",
                    "is_active": True,
                    "is_public": True,
                },
            )
            created_count += int(created)
        self.stdout.write(self.style.SUCCESS(f"Planos verificados; novos: {created_count}."))
