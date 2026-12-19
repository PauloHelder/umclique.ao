from django.urls import path

from .views import OrganizationCurrentView, OrganizationListCreateView

app_name = "organizations_api"

urlpatterns = [
    path("organizations/", OrganizationListCreateView.as_view(), name="list"),
    path("organizations/current/", OrganizationCurrentView.as_view(), name="current"),
]
