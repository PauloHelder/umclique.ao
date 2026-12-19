"""Rotas do projecto umclique."""
from django.urls import include, path

urlpatterns = [
    path("", include("apps.core.urls")),
]
