"""Desenvolvimento local — DEBUG activo, sem HTTPS, email capturado pelo Mailhog."""
from .base import *
from .base import env

DEBUG = True

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "0.0.0.0"])
INTERNAL_IPS = ["127.0.0.1"]

# Em desenvolvimento o Django serve os estáticos directamente.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
