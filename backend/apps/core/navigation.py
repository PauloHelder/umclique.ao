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
    active_prefix: str | None = None
    # Itens com `topbar=True` aparecem no menu superior (dropdown "Organização"),
    # não na barra lateral.
    topbar: bool = False


NAVIGATION = [
    NavItem("Dashboard", "core:home", "layout-dashboard", "analytics.dashboard"),
    NavItem(
        "Inbox",
        "inbox:conversation_list",
        "inbox",
        "inbox.view",
        active_prefix="inbox:",
    ),
    NavItem("Contactos", "crm:contact_list", "contact", "contacts.view"),
    NavItem("Leads", "crm:lead_list", "target", "leads.view"),
    NavItem("Tarefas", "crm:task_list", "list-todo", "tasks.view"),
    NavItem(
        "Marcações",
        "appointments:agenda",
        "calendar",
        "appointments.view",
        active_prefix="appointments:",
    ),
    NavItem(
        "WhatsApp",
        "whatsapp:index",
        "message-circle",
        "templates.view",
        active_prefix="whatsapp:",
    ),
    NavItem(
        "Organização",
        "organizations:settings",
        "building-2",
        "tenant.view",
        topbar=True,
    ),
    NavItem("Equipa", "organizations:team", "user-round", "members.view", topbar=True),
    NavItem("Notificações", "notifications:list", "bell"),
    NavItem(
        "Automações",
        "automation:workflow_list",
        "sliders-horizontal",
        "automation.view",
        active_prefix="automation:",
    ),
    NavItem(
        "Conhecimento & IA",
        "knowledge:home",
        "book-open",
        "knowledge.view",
        active_prefix="knowledge:",
    ),
    NavItem(
        "Marketing",
        "marketing:home",
        "mail",
        "marketing.view",
        active_prefix="marketing:",
    ),
    NavItem(
        "Analytics",
        "analytics:dashboard",
        "history",
        "analytics.dashboard",
        active_prefix="analytics:",
    ),
    NavItem(
        "Facturação",
        "billing:overview",
        "credit-card",
        "billing.view",
        active_prefix="billing:",
    ),
    NavItem(
        "Plataforma",
        "platform_admin:dashboard",
        "shield",
        "platform.organizations.manage",
        active_prefix="platform_admin:",
    ),
    NavItem(
        "Customer Success",
        "customer_success:dashboard",
        "users",
        "cs.team",
        active_prefix="customer_success:",
    ),
]


def _visible_items(request, *, topbar: bool = False) -> list[dict]:
    """Itens do menu que o utilizador pode abrir. Esconder é só UI — a view valida de novo."""
    current = request.resolver_match.view_name if request.resolver_match else ""
    items = []
    for item in NAVIGATION:
        if item.topbar != topbar:
            continue
        if item.permission == "cs.team":
            if not (
                getattr(request.user, "is_platform_admin", False)
                or getattr(request.user, "is_customer_success_staff", False)
            ):
                continue
        elif item.permission and not has_permission(
            request.user, item.permission, request.membership
        ):
            continue
        active = current == item.url_name or bool(
            item.active_prefix and current.startswith(item.active_prefix)
        )
        items.append(
            {
                "label": item.label,
                "url": reverse(item.url_name),
                "icon": item.icon,
                "active": active,
            }
        )
    return items


def visible_navigation(request) -> list[dict]:
    """Itens da barra lateral (sem os itens do menu superior)."""
    return _visible_items(request, topbar=False)


def visible_topbar_navigation(request) -> list[dict]:
    """Itens do menu superior — dropdown "Organização" (configurações e equipa)."""
    return _visible_items(request, topbar=True)
