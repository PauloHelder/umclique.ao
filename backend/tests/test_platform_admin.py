"""Sprint 13 - Superadmin & Platform Management."""

import pytest
from django.core.exceptions import PermissionDenied
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.billing import services as billing_services
from apps.organizations.models import Membership
from apps.platform_admin import services
from apps.platform_admin.models import AuditLog
from tests.factories import make_user

pytestmark = pytest.mark.django_db


def platform_headers(user):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}"}


def test_platform_admin_controls_organizations_and_audits(workspace):
    admin = make_user("superadmin@x.ao", is_platform_admin=True)
    org = workspace.organization

    updated = services.update_organization_status(actor=admin, organization=org, status="suspended", reason="teste")
    assert updated.status == "suspended"
    updated.tenant.refresh_from_db()
    assert updated.tenant.status == "suspended"

    logs = AuditLog.objects.filter(action="organization.status_changed", target_id=str(org.public_id))
    assert logs.count() == 1
    assert logs.first().actor_id == admin.id
    assert logs.first().metadata["to"] == "suspended"


def test_non_platform_admin_blocked(workspace):
    with pytest.raises(PermissionDenied):
        services.global_metrics(actor=workspace.owner)


def test_plan_limits_and_states_updatable_and_audited():
    admin = make_user("superadmin2@x.ao", is_platform_admin=True)
    plan = billing_services.create_plan(actor=admin, name="Base", slug="base", limits={"max_users": 1}, features={"whatsapp": False})

    updated = services.update_plan(actor=admin, plan=plan, is_active=False, limits={"max_users": 10}, features={"whatsapp": True})
    assert updated.is_active is False
    assert updated.limits["max_users"] == 10
    assert updated.features["whatsapp"] is True
    assert AuditLog.objects.filter(action="plan.updated", target_id=str(plan.public_id)).exists()


def test_platform_api_metrics_and_audit_logs(workspace, client):
    admin = make_user("superadmin3@x.ao", is_platform_admin=True)
    # gera um log
    services.update_organization_status(actor=admin, organization=workspace.organization, status="active")

    headers = platform_headers(admin)
    metrics = client.get('/api/v1/platform/metrics/', **headers)
    assert metrics.status_code == 200
    assert metrics.json()['organizations_total'] >= 1

    logs = client.get('/api/v1/platform/audit-logs/', **headers)
    assert logs.status_code == 200
    assert logs.json()['count'] >= 1

    # utilizador normal nao acede
    token, _ = Token.objects.get_or_create(user=workspace.owner)
    forbidden = client.get('/api/v1/platform/metrics/', HTTP_AUTHORIZATION=f'Token {token.key}')
    assert forbidden.status_code == 403


# --- Criação de utilizadores (PRD Módulo 02 — gestão de utilizadores) ---


def test_pagina_de_utilizadores_abre_sem_erro(workspace, client):
    """Regressão: a listagem ordenava por `date_joined` (campo inexistente) e rebentava."""
    admin = make_user("superadmin-list@x.ao", is_platform_admin=True)
    client.force_login(admin)

    page = client.get("/platform/users/")

    assert page.status_code == 200
    assert workspace.owner.email in page.content.decode()


def test_superadmin_cria_utilizador_pela_web_com_organizacao(workspace, client):
    admin = make_user("superadmin-create@x.ao", is_platform_admin=True)
    client.force_login(admin)

    formulario = client.get("/platform/users/novo/")
    assert formulario.status_code == 200
    assert "Novo utilizador" in formulario.content.decode()

    response = client.post(
        "/platform/users/novo/",
        {
            "email": "novo-utilizador@x.ao",
            "full_name": "Novo Utilizador",
            "password": "Senha-forte-123",
            "organization": str(workspace.organization.pk),
            "role": "agent",
        },
    )

    assert response.status_code == 302
    user = User.objects.get(email="novo-utilizador@x.ao")
    assert user.full_name == "Novo Utilizador"
    assert user.check_password("Senha-forte-123")
    membership = Membership.objects.unscoped().get(
        user=user, organization=workspace.organization
    )
    assert membership.status == Membership.Status.ACTIVE
    assert membership.role.key == "agent"
    assert AuditLog.objects.filter(
        action="user.created", target_id=str(user.public_id)
    ).exists()


def test_criar_utilizador_web_exige_superadmin(workspace, client):
    client.force_login(workspace.owner)

    assert client.get("/platform/users/novo/").status_code == 403
    assert client.get("/platform/users/").status_code == 403
    response = client.post(
        "/platform/users/novo/",
        {
            "email": "tentativa@x.ao",
            "full_name": "Tentativa",
            "password": "Senha-forte-123",
        },
    )
    assert response.status_code == 403
    assert not User.objects.filter(email="tentativa@x.ao").exists()


def test_criar_utilizador_web_rejeita_email_duplicado(workspace, client):
    admin = make_user("superadmin-dup@x.ao", is_platform_admin=True)
    client.force_login(admin)

    response = client.post(
        "/platform/users/novo/",
        {
            "email": workspace.owner.email.upper(),
            "full_name": "Duplicado",
            "password": "Senha-forte-123",
        },
    )

    assert response.status_code == 200  # volta a renderizar o form com erro
    assert "Ja existe uma conta" in response.content.decode()
    assert User.objects.filter(email__iexact=workspace.owner.email).count() == 1


def test_api_cria_utilizador(workspace, client):
    admin = make_user("superadmin-api@x.ao", is_platform_admin=True)
    headers = platform_headers(admin)

    response = client.post(
        "/api/v1/platform/users/",
        data={
            "email": "api-user@x.ao",
            "full_name": "API User",
            "password": "Senha-forte-123",
            "organization": str(workspace.organization.public_id),
            "role": "supervisor",
        },
        content_type="application/json",
        **headers,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "api-user@x.ao"
    assert body["is_active"] is True
    user = User.objects.get(public_id=body["public_id"])
    membership = Membership.objects.unscoped().get(
        user=user, organization=workspace.organization
    )
    assert membership.status == Membership.Status.ACTIVE
    assert membership.role.key == "supervisor"

    # duplicado → 400
    duplicado = client.post(
        "/api/v1/platform/users/",
        data={"email": "api-user@x.ao", "full_name": "Outro", "password": "Senha-forte-123"},
        content_type="application/json",
        **headers,
    )
    assert duplicado.status_code == 400
    assert "Ja existe uma conta" in str(duplicado.json()["error"]["message"])

    # sem organização → só cria a conta
    sem_org = client.post(
        "/api/v1/platform/users/",
        data={"email": "sem-org@x.ao", "full_name": "Sem Org", "password": "Senha-forte-123"},
        content_type="application/json",
        **headers,
    )
    assert sem_org.status_code == 201
    assert Membership.objects.unscoped().filter(user__email="sem-org@x.ao").exists() is False

    # utilizador normal não acede
    token, _ = Token.objects.get_or_create(user=workspace.owner)
    forbidden = client.post(
        "/api/v1/platform/users/",
        data={"email": "bloqueado@x.ao", "full_name": "Bloqueado", "password": "Senha-forte-123"},
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Token {token.key}",
    )
    assert forbidden.status_code == 403
    assert not User.objects.filter(email="bloqueado@x.ao").exists()
