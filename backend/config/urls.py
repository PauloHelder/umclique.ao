"""Rotas do projecto umclique."""

from django.urls import include, path

from apps.whatsapp import webhook_views

urlpatterns = [
    path("", include("apps.core.urls")),
    path("auth/", include("apps.accounts.urls")),
    path("organizations/", include("apps.organizations.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("crm/", include("apps.crm.urls")),
    path("whatsapp/", include("apps.whatsapp.urls")),
    path("inbox/", include("apps.whatsapp.inbox_urls")),
    path("automation/", include("apps.automation.urls")),
    path("appointments/", include("apps.appointments.urls")),
    path("knowledge/", include("apps.knowledge.urls")),
    path("analytics/", include("apps.analytics.urls")),
    path("billing/", include("apps.billing.urls")),
    path("platform/", include("apps.platform_admin.urls")),
    path("webhooks/meta/whatsapp/", webhook_views.meta_webhook, name="webhook_meta_whatsapp"),
    path("webhooks/evolution/", webhook_views.evolution_webhook, name="webhook_evolution"),
    path("api/v1/", include("apps.accounts.api_urls")),
    path("api/v1/", include("apps.organizations.api.urls")),
    path("api/v1/", include("apps.whatsapp.api_urls")),
    path("api/v1/", include("apps.automation.api_urls")),
    path("api/v1/", include("apps.appointments.api_urls")),
    path("api/v1/", include("apps.knowledge.api_urls")),
    path("api/v1/", include("apps.marketing.api_urls")),
    path("api/v1/", include("apps.analytics.api_urls")),
    path("api/v1/", include("apps.billing.api_urls")),
    path("api/v1/", include("apps.platform_admin.api_urls")),
    path("api/v1/", include("apps.customer_success.api_urls")),
]
