from django.urls import path

from . import views

app_name = "whatsapp"

urlpatterns = [
    path("", views.IndexView.as_view(), name="index"),
    path("channels/", views.ChannelListView.as_view(), name="channel_list"),
    path("channels/new/", views.ChannelCreateView.as_view(), name="channel_create"),
    path(
        "channels/<uuid:public_id>/",
        views.ChannelDetailView.as_view(),
        name="channel_detail",
    ),
    path(
        "channels/<uuid:public_id>/agent/",
        views.ChannelAgentUpdateView.as_view(),
        name="channel_agent_update",
    ),
    path(
        "channels/<uuid:public_id>/edit/", views.ChannelUpdateView.as_view(), name="channel_update"
    ),
    path("channels/<uuid:public_id>/sync/", views.ChannelSyncView.as_view(), name="channel_sync"),
    path(
        "channels/<uuid:public_id>/toggle/",
        views.ChannelToggleView.as_view(),
        name="channel_toggle",
    ),
    path("templates/", views.TemplateListView.as_view(), name="template_list"),
    path(
        "templates/sync/<uuid:public_id>/",
        views.TemplateSyncView.as_view(),
        name="template_sync",
    ),
    path("events/", views.WebhookEventListView.as_view(), name="event_list"),
    path("costs/", views.CostsView.as_view(), name="costs"),
]
