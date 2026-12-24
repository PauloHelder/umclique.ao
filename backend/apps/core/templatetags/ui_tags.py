"""Componentes de interface usados pelos templates (`{% load ui_tags %}`)."""

import re
from functools import cache

from django import template
from django.contrib.staticfiles import finders
from django.utils.html import escape
from django.utils.safestring import mark_safe

from apps.core.navigation import visible_navigation, visible_topbar_navigation
from apps.notifications.services import unread_count
from apps.organizations.services import get_active_memberships

register = template.Library()

_SVG_OPEN_TAG = re.compile(r"<svg\b([^>]*)>")
_SVG_OVERRIDDEN_ATTRS = re.compile(r'\s(?:width|height|class)="[^"]*"')


@cache
def _icon_source(name: str) -> str:
    path = finders.find(f"icons/{name}.svg")
    if path is None:
        raise template.TemplateSyntaxError(
            f"Ícone Lucide '{name}' inexistente. Acrescentá-lo a ICONS em scripts/copy-vendor.mjs."
        )
    with open(path, encoding="utf-8") as handle:
        return handle.read()


@register.filter
def initials(value) -> str:
    """Iniciais para avatares: primeira letra do primeiro e do último nome."""
    words = [word for word in str(value or "").strip().split() if word]
    if not words:
        return "?"
    letters = words[0][0] + (words[-1][0] if len(words) > 1 else "")
    return letters.upper()[:2]


@register.simple_tag
def icon(name: str, css_class: str = "size-[18px]"):
    """SVG Lucide inline (herda `currentColor`). Decorativo: o texto ao lado dá o significado."""

    def restyle(match):
        attributes = _SVG_OVERRIDDEN_ATTRS.sub("", match.group(1))
        return f'<svg class="{escape(css_class)}" aria-hidden="true" focusable="false"{attributes}>'

    return mark_safe(_SVG_OPEN_TAG.sub(restyle, _icon_source(name), count=1))


@register.inclusion_tag("components/layout/sidebar.html", takes_context=True)
def sidebar(context):
    return {"items": visible_navigation(context["request"])}


@register.inclusion_tag("components/layout/topbar.html", takes_context=True)
def topbar(context):
    # O contexto de uma inclusion tag não herda as variáveis do pedido: passam-se explicitamente.
    request = context["request"]
    user = request.user
    return {
        "request": request,
        "user": user,
        "csrf_token": context.get("csrf_token"),
        "unread_count": unread_count(user),
        "organization_count": get_active_memberships(user).count(),
        "org_items": visible_topbar_navigation(request),
    }
