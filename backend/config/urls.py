"""Rotas do projecto umclique."""
from django.urls import include, path

urlpatterns = [
    path("", include("apps.core.urls")),
    path("auth/", include("apps.accounts.urls")),
    path("organizations/", include("apps.organizations.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("crm/", include("apps.crm.urls")),
    path("api/v1/", include("apps.accounts.api_urls")),
    path("api/v1/", include("apps.organizations.api.urls")),
]
