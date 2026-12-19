"""Uso nos templates: `{% load perm_tags %}{{ perms_key|has:"contacts.create" }}`.

Serve apenas para esconder botões — a defesa real está no servidor (PERMISSIONS_MATRIX.md §4).
"""
from django import template

register = template.Library()


@register.filter
def has(checker, key: str) -> bool:
    try:
        return key in checker
    except TypeError:
        return False
