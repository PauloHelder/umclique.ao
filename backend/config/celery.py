"""Configuração do Celery para o projecto umclique.

As tasks recebem sempre `tenant_id` no payload (PRD — regra global 14).
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")

app = Celery("umclique")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
