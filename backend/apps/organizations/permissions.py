"""Matriz papel × permissão — fonte: `docs/PERMISSIONS_MATRIX.md` (obrigatório sincronizar).

Cada entrada: `(key, rótulo PT, acção, papéis)`. A acção `None` significa «último segmento
da key». O módulo é o número do módulo PRD (01–13).

`tests/test_permissions.py` lê o Markdown e compara com esta tabela, para que nunca
fiquem dessincronizadas.
"""

from apps.organizations.models import Membership, Role

# Papéis do sistema (PRD Módulo 02): Owner · Admin · Supervisor · Agent · Marketing Manager · Analyst
SYSTEM_ROLES: dict[str, str] = {
    "owner": "Owner",
    "admin": "Administrador",
    "supervisor": "Supervisor",
    "agent": "Atendente",
    "marketing_manager": "Gestor de Marketing",
    "analyst": "Analista",
}

OW = ("owner",)
OW_AD = ("owner", "admin")
OW_AD_SU = ("owner", "admin", "supervisor")
OW_AD_SU_AG = ("owner", "admin", "supervisor", "agent")
OW_AD_MM = ("owner", "admin", "marketing_manager")
OW_AD_SU_AG_MM = ("owner", "admin", "supervisor", "agent", "marketing_manager")
OW_AD_MM_AN = ("owner", "admin", "marketing_manager", "analyst")
OW_AD_SU_MM_AN = ("owner", "admin", "supervisor", "marketing_manager", "analyst")
ALL = OW_AD_SU_AG_MM + ("analyst",)

PERMISSION_MATRIX: dict[str, list[tuple[str, str, str | None, tuple[str, ...]]]] = {
    "01": [
        ("tenant.view", "Ver dados da organização", None, OW_AD),
        ("tenant.update", "Editar dados da organização", None, OW_AD),
        ("tenant.subscription.view", "Ver a subscrição da organização", None, OW_AD),
    ],
    "02": [
        ("members.view", "Ver membros", None, OW_AD_SU),
        ("members.invite", "Convidar membros", None, OW_AD),
        ("members.update", "Editar membros", None, OW_AD),
        ("members.remove", "Remover membros", None, OW_AD),
        ("roles.view", "Ver papéis", None, OW_AD),
        ("roles.manage", "Gerir papéis", None, OW_AD),
        ("profile.update", "Editar o próprio perfil", None, ALL),
    ],
    "03": [
        ("contacts.view", "Ver contactos", None, ALL),
        ("contacts.create", "Criar contactos", None, OW_AD_SU_AG_MM),
        ("contacts.update", "Editar contactos", None, OW_AD_SU_AG_MM),
        ("contacts.delete", "Eliminar contactos", None, OW_AD),
        ("contacts.import", "Importar contactos", None, OW_AD_SU + ("marketing_manager",)),
        ("contacts.export", "Exportar contactos", None, OW_AD_SU_MM_AN),
        ("leads.view", "Ver leads", None, ALL),
        ("leads.manage", "Gerir leads", None, OW_AD_SU_AG_MM),
        ("pipeline.view", "Ver pipeline", None, ALL),
        ("pipeline.manage", "Gerir pipeline", None, OW_AD_SU),
        ("opportunities.manage", "Gerir oportunidades", None, OW_AD_SU_AG_MM),
        ("tasks.view", "Ver tarefas", None, ALL),
        ("tasks.manage", "Gerir tarefas", None, OW_AD_SU_AG_MM),
        ("custom_fields.manage", "Gerir campos personalizados", None, OW_AD),
    ],
    "04": [
        ("channels.view", "Ver canais", None, OW_AD_SU + ("analyst",)),
        ("channels.manage", "Gerir canais", None, OW_AD),
        ("templates.view", "Ver templates", None, ALL),
        ("templates.manage", "Gerir templates", None, OW_AD_MM),
        ("whatsapp.costs.view", "Ver custos de WhatsApp", None, OW_AD_SU_MM_AN),
    ],
    "05": [
        ("inbox.view", "Ver inbox", None, ALL),
        ("inbox.reply", "Responder na inbox", None, OW_AD_SU_AG),
        ("inbox.assign", "Atribuir conversas", None, OW_AD_SU),
        ("inbox.transfer", "Transferir conversas", None, OW_AD_SU_AG),
        ("inbox.notes", "Adicionar notas internas", None, OW_AD_SU_AG),
        ("inbox.close", "Fechar conversas", None, OW_AD_SU_AG),
        ("inbox.reopen", "Reabrir conversas", None, OW_AD_SU),
    ],
    "06": [
        ("appointments.view", "Ver marcações", None, ALL),
        ("appointments.manage", "Gerir marcações", None, OW_AD_SU_AG),
        ("services.manage", "Gerir serviços", None, OW_AD),
        ("professionals.manage", "Gerir profissionais", None, OW_AD),
        ("availability.manage", "Gerir disponibilidade", None, OW_AD_SU),
    ],
    "07": [
        ("automation.view", "Ver automações", None, OW_AD_SU_MM_AN),
        ("automation.manage", "Gerir automações", None, OW_AD_MM),
        ("automation.executions.view", "Ver execuções de automação", None, OW_AD_SU_MM_AN),
    ],
    "08": [
        ("knowledge.view", "Ver base de conhecimento", None, ALL),
        ("knowledge.manage", "Gerir base de conhecimento", None, OW_AD_MM),
        ("ai_agents.view", "Ver agentes de IA", None, ALL),
        ("ai_agents.manage", "Gerir agentes de IA", None, OW_AD),
        ("ai_costs.view", "Ver custos de IA", None, OW_AD + ("analyst",)),
    ],
    "09": [
        ("marketing.view", "Ver marketing", None, OW_AD_SU_MM_AN),
        ("campaigns.manage", "Gerir campanhas", None, OW_AD_MM),
        ("segments.manage", "Gerir segmentos", None, OW_AD_MM),
        ("content.manage", "Gerir conteúdos", None, OW_AD_MM),
        ("consent.manage", "Gerir consentimentos", None, OW_AD_SU_AG_MM),
    ],
    "10": [
        ("analytics.dashboard", "Ver dashboard geral", "view", ALL),
        ("analytics.support", "Ver dashboard de atendimento", "view", OW_AD_SU + ("analyst",)),
        ("analytics.sales", "Ver dashboard comercial", "view", OW_AD_SU + ("analyst",)),
        ("analytics.marketing", "Ver dashboard de marketing", "view", OW_AD_SU_MM_AN),
        ("reports.export", "Exportar relatórios", None, OW_AD_SU_MM_AN),
    ],
    "11": [
        ("billing.view", "Ver facturação", None, OW_AD),
        ("billing.manage", "Gerir facturação", None, OW),
    ],
    "12": [
        ("notifications.preferences", "Editar preferências de notificação", "update", ALL),
        ("notifications.broadcast", "Enviar comunicações gerais", None, OW_AD),
    ],
    # Módulo 13 — sem papéis de organização; controlado por `user.is_platform_admin`.
    "13": [
        ("cs.contracts.manage", "Gerir contratos de serviço", None, ()),
        ("cs.projects.manage", "Gerir projectos de implementação", None, ()),
        ("cs.tickets.manage", "Gerir tickets de suporte", None, ()),
        ("cs.tickets.view", "Ver tickets de suporte", None, ()),
        ("platform.organizations.manage", "Gerir organizações da plataforma", None, ()),
        ("platform.plans.manage", "Gerir planos", None, ()),
        ("platform.audit.view", "Ver registo de auditoria", None, ()),
        ("platform.data.view", "Ver dados de clientes", None, ()),
    ],
}


def permission_keys_for_membership(membership) -> set[str]:
    """Chaves de permissão de uma membership (em cache na própria instância do pedido)."""
    cached = getattr(membership, "_permission_keys", None)
    if cached is not None:
        return cached
    keys: set[str] = set()
    role = membership.role
    if membership.status == Membership.Status.ACTIVE and role is not None and role.is_active:
        keys = set(role.permissions.values_list("key", flat=True))
    membership._permission_keys = keys
    return keys


def _active_membership(user, membership) -> object | None:
    """Membership a usar na verificação: a indicada ou a do contexto do pedido."""
    from apps.tenants.context import get_current_membership

    resolved = membership if membership is not None else get_current_membership()
    if resolved is not None and resolved.user_id != user.pk:
        return None
    return resolved


def has_permission(user, key: str, membership=None) -> bool:
    """Verificação no servidor — negar por defeito (PERMISSIONS_MATRIX.md §1).

    O superadministrador da plataforma não passa pelas permissões de organização (PRD 3.1).
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_platform_admin:
        return True
    resolved = _active_membership(user, membership)
    if resolved is None:
        return False
    return key in permission_keys_for_membership(resolved)


def permission_keys_for_user(user, membership=None) -> set[str]:
    if not getattr(user, "is_authenticated", False):
        return set()
    resolved = _active_membership(user, membership)
    if resolved is None:
        return set()
    return set(permission_keys_for_membership(resolved))


class PermissionChecker:
    """Objecto exposto aos templates como `perms_key` (PERMISSIONS_MATRIX.md §4).

    Resolve as permissões apenas no primeiro uso.
    """

    _UNSET = object()

    def __init__(self, user, membership=None):
        self._user = user
        self._membership = membership
        self._keys = self._UNSET

    @property
    def keys(self):
        if self._keys is self._UNSET:
            user = self._user
            if user.is_authenticated and user.is_platform_admin:
                self._keys = None  # sem restrições
            else:
                self._keys = permission_keys_for_user(user, self._membership)
        return self._keys

    def __contains__(self, key: str) -> bool:
        keys = self.keys
        return True if keys is None else key in keys

    def __bool__(self) -> bool:
        keys = self.keys
        return keys is None or bool(keys)


def system_role(key: str) -> Role:
    return Role.objects.get(is_system=True, key=key)
