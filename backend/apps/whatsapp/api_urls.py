from django.urls import include, path

from .api import WebhookReprocessView

app_name = "whatsapp_api"

urlpatterns = [
    path("internal/webhooks/reprocess/", WebhookReprocessView.as_view(), name="webhook_reprocess"),
    path("", include("apps.whatsapp.inbox_api_urls")),
]
