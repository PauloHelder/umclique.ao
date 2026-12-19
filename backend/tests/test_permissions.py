"""Validação da matriz de permissões e sincronização com docs/PERMISSIONS_MATRIX.md."""
import re
from pathlib import Path

import pytest
from django.conf import settings

from apps.organizations.models import Permission, Role
from apps.organizations.permissions import (
    PERMISSION_MATRIX,
    SYSTEM_ROLES,
    PermissionChecker,
    has_permission,
)
from tests.factories import add_user_to, make_user

pytestmark = pytest.mark.django_db

DOC_PATH = Path(settings.BASE_DIR).parent / "docs" / "PERMISSIONS_MATRIX.md"


def extrair_permissoes_do_markdown() -> set[str]:
    """Lê todas as permissões declaradas nas tabelas de docs/PERMISSIONS_MATRIX.md."""
    conteudo = DOC_PATH.read_text(encoding="utf-8")
    # Padrão: | `modulo.accao` | (com anotação opcional entre parênteses após a chave)
    return set(re.findall(r"\|\s*`([a-z_0-9]+(?:\.[a-z_0-9]+)+)`[^|]*\|", conteudo))


def test_markdown_e_codigo_tem_as_mesmas_permissoes():
    """Garante que a matriz em código nunca fica dessincronizada do documento de arquitectura."""
    permissoes_md = extrair_permissoes_do_markdown()
    permissoes_py = {key for entries in PERMISSION_MATRIX.values() for key, _, _, _ in entries}

    assert permissoes_md, "Não foram encontradas permissões no documento PERMISSIONS_MATRIX.md"
    assert permissoes_py == permissoes_md


def test_todas_as_permissoes_estao_semeadas_na_base_de_dados():
    total_esperado = sum(len(entries) for entries in PERMISSION_MATRIX.values())
    assert Permission.objects.count() == total_esperado


def test_todos_os_papeis_do_sistema_estao_criados():
    papeis_db = set(Role.objects.filter(is_system=True).values_list("key", flat=True))
    assert papeis_db == set(SYSTEM_ROLES.keys())


def test_owner_tem_acesso_a_gestao_e_faturacao(workspace):
    # Owner tem permissões críticas de gestão
    assert has_permission(workspace.owner, "tenant.update", workspace.membership)
    assert has_permission(workspace.owner, "billing.manage", workspace.membership)
    assert has_permission(workspace.owner, "members.invite", workspace.membership)


def test_atendente_tem_permissoes_limitadas_e_sem_faturacao(workspace):
    agente_membership = add_user_to(workspace, "atendente@example.com", "agent")
    user = agente_membership.user

    # Concedido ao atendente
    assert has_permission(user, "inbox.reply", agente_membership)
    assert has_permission(user, "contacts.create", agente_membership)

    # Negado ao atendente (deny by default)
    assert not has_permission(user, "billing.manage", agente_membership)
    assert not has_permission(user, "tenant.update", agente_membership)
    assert not has_permission(user, "members.invite", agente_membership)


def test_superadmin_da_plataforma_tem_todas_as_permissoes(workspace):
    admin = make_user("superadmin@umclique.ao", is_platform_admin=True)

    assert has_permission(admin, "qualquer.coisa.inexistente")
    assert has_permission(admin, "billing.manage")
    checker = PermissionChecker(admin)
    assert "qualquer.coisa" in checker


def test_permission_checker_em_templates(workspace):
    checker = PermissionChecker(workspace.owner, workspace.membership)
    assert "tenant.view" in checker
    assert "permissao.inexistente" not in checker
