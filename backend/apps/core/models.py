"""Base partilhada por todas as apps do projecto (DATABASE_DESIGN.md §1)."""
from django.db import models


class TimestampedModel(models.Model):
    """`created_at` / `updated_at` em todas as tabelas."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
