from django.urls import path

from . import views

app_name = "organizations"

urlpatterns = [
    path("new/", views.OrganizationCreateView.as_view(), name="create"),
    path("settings/", views.OrganizationSettingsView.as_view(), name="settings"),
]
