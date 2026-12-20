"""Itens do menu lateral. Só aparecem módulos já implementados (sem links para páginas inexistentes)."""

from dataclasses import dataclass

from django.urls import reverse

from apps.organizations.permissions import has_permission


@dataclass(frozen=True)
class NavItem:
    label: str
    url_name: str
    icon: str
    permission: str | None = None


NAVIGATION = (
    NavItem("Dashboard", "core:home", "layout-dashboard", "analytics.dashboard"),
    NavItem("Contactos", "crm:contact_list", "contact", "contacts.view"),
    NavItem("Leads", "crm:lead_list", "target", "leads.view"),
    NavItem("Tarefas", "crm:task_list", "list-todo", "tasks.view"),
    NavItem("Organização", "organizations:settings", "building-2", "tenant.view"),
    NavItem("Notificações", "notifications:list", "bell"),
)


def visible_navigation(request) -> list[dict]:
    """Itens que o utilizador pode abrir. Esconder é só UI — a view valida a permissão de novo."""
    current = request.resolver_match.view_name if request.resolver_match else ""
    items = []
    for item in NAVIGATION:
        if item.permission and not has_permission(
            request.user, item.permission, request.membership
        ):
            continue
        items.append(
            {
                "label": item.label,
                "url": reverse(item.url_name),
                "icon": item.icon,
                "active": current == item.url_name,
            }
        )
    return items
