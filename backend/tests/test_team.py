"""Equipa: convites de utilizadores, gestão de papéis e remoção (PRD Módulo 02)."""

import re

import pytest
from django.core import mail
from django.urls import reverse

from apps.accounts.models import User
from apps.organizations.models import Membership
from tests.factories import add_user_to, make_user, open_session

pytestmark = pytest.mark.django_db

TEAM = reverse("organizations:team")
INVITE = reverse("organizations:member_invite")
LOGIN = reverse("accounts:login")


def extrair_link_convite(corpo: str) -> str:
    match = re.search(r"https?://[^\s]+/auth/password-reset/confirm/[^/\s]+/[^/\s]+/", corpo)
    assert match, "o email de convite não contém o link"
    return match.group(0)


# --- Página ---


def test_owner_abre_a_equipa_com_seta_de_voltar_e_convite(workspace, client):
    open_session(client, workspace.owner, workspace)

    page = client.get(TEAM)

    assert page.status_code == 200
    corpo = page.content.decode()
    assert workspace.owner.email in corpo
    assert "Convidar membro" in corpo
    assert "←" in corpo  # seta de voltar
    assert "Dashboard" in corpo  # breadcrumb


def test_supervisor_ve_a_equipa_mas_nao_convida(workspace, client):
    supervisor = add_user_to(workspace, "supervisor@x.ao", "supervisor")
    open_session(client, supervisor.user, workspace)

    page = client.get(TEAM)
    assert page.status_code == 200
    assert "Convidar membro" not in page.content.decode()

    resposta = client.post(
        INVITE, {"email": "novo@x.ao", "full_name": "Novo", "role": "agent"}
    )
    assert resposta.status_code == 403
    assert not User.objects.filter(email="novo@x.ao").exists()


def test_agente_nao_acede_a_equipa(workspace, client):
    agente = add_user_to(workspace, "agente@x.ao", "agent")
    open_session(client, agente.user, workspace)

    assert client.get(TEAM).status_code == 403
    assert (
        client.post(
            INVITE, {"email": "novo@x.ao", "full_name": "Novo", "role": "agent"}
        ).status_code
        == 403
    )


# --- Convite ---


def test_convite_cria_utilizador_pendente_e_envia_email(workspace, client):
    open_session(client, workspace.owner, workspace)

    response = client.post(
        INVITE,
        {"email": "novo@exemplo.ao", "full_name": "Novo Colaborador", "role": "agent"},
    )

    assert response.status_code == 302
    user = User.objects.get(email="novo@exemplo.ao")
    assert user.full_name == "Novo Colaborador"
    assert not user.has_usable_password()  # password definida pelo convite
    membership = Membership.objects.unscoped().get(
        user=user, organization=workspace.organization
    )
    assert membership.status == Membership.Status.INVITED
    assert membership.role.key == "agent"
    assert membership.invited_by_id == workspace.owner.pk
    # email com o link para definir a password
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["novo@exemplo.ao"]
    extrair_link_convite(mail.outbox[0].body)


def test_convite_para_utilizador_existente_usa_o_login(workspace, client):
    existente = make_user("existente@x.ao")
    open_session(client, workspace.owner, workspace)

    response = client.post(
        INVITE, {"email": existente.email, "role": "supervisor"}
    )

    assert response.status_code == 302
    membership = Membership.objects.unscoped().get(
        user=existente, organization=workspace.organization
    )
    assert membership.status == Membership.Status.INVITED
    assert membership.role.key == "supervisor"
    assert len(mail.outbox) == 1
    # conta com password: o link leva ao login
    assert "/auth/login/" in mail.outbox[0].body


def test_convite_rejeita_membro_duplicado(workspace, client):
    open_session(client, workspace.owner, workspace)

    response = client.post(
        INVITE,
        {"email": workspace.owner.email, "full_name": "Duplicado", "role": "agent"},
        follow=True,
    )

    assert response.status_code == 200
    assert "já pertence" in response.content.decode()
    # só uma membership para o owner
    assert (
        Membership.objects.unscoped()
        .filter(organization=workspace.organization, user=workspace.owner)
        .count()
        == 1
    )


def test_convite_de_email_invalido_mostra_erro(workspace, client):
    open_session(client, workspace.owner, workspace)

    response = client.post(INVITE, {"email": "nao-e-email", "role": "agent"})

    assert response.status_code == 302
    assert not User.objects.filter(email="nao-e-email").exists()


# --- Aceitação do convite ---


def test_convidado_define_password_e_aceita_o_convite_no_login(client, workspace):
    open_session(client, workspace.owner, workspace)
    client.post(
        INVITE,
        {"email": "convocado@x.ao", "full_name": "Convocado", "role": "supervisor"},
    )
    link = extrair_link_convite(mail.outbox[0].body)
    client.logout()

    # definir a password pelo link do convite
    resposta = client.get(link)
    assert resposta.status_code == 302
    url_formulario = resposta.url
    nova_password = "Senha-nova-456"
    definir = client.post(
        url_formulario,
        {"new_password1": nova_password, "new_password2": nova_password},
    )
    assert definir.status_code == 302

    # entrar: o convite é aceite automaticamente
    entrar = client.post(
        LOGIN, {"username": "convocado@x.ao", "password": nova_password}
    )
    assert entrar.status_code == 302
    membership = Membership.objects.unscoped().get(
        user__email="convocado@x.ao", organization=workspace.organization
    )
    assert membership.status == Membership.Status.ACTIVE
    assert membership.joined_at is not None


def test_membro_existente_que_entra_aceita_o_convite(client, workspace):
    existente = make_user("pendente@x.ao")
    open_session(client, workspace.owner, workspace)
    client.post(INVITE, {"email": existente.email, "role": "agent"})
    client.logout()

    entrar = client.post(LOGIN, {"username": existente.email, "password": "Senha-forte-123"})

    assert entrar.status_code == 302
    membership = Membership.objects.unscoped().get(
        user=existente, organization=workspace.organization
    )
    assert membership.status == Membership.Status.ACTIVE


# --- Papéis ---


def test_owner_altera_o_papel_de_um_membro(workspace, client):
    membro = add_user_to(workspace, "membro@x.ao", "agent")
    open_session(client, workspace.owner, workspace)

    response = client.post(
        reverse("organizations:member_role", args=[membro.public_id]),
        {"role": "supervisor"},
    )

    assert response.status_code == 302
    membro.refresh_from_db()
    assert membro.role.key == "supervisor"


def test_nao_altera_o_proprio_papel(workspace, client):
    open_session(client, workspace.owner, workspace)

    response = client.post(
        reverse("organizations:member_role", args=[workspace.membership.public_id]),
        {"role": "agent"},
    )

    assert response.status_code == 302
    workspace.membership.refresh_from_db()
    assert workspace.membership.role.key == "owner"


def test_admin_nao_rebaixa_nem_remove_o_ultimo_owner(workspace, client):
    admin_membership = add_user_to(workspace, "admin@x.ao", "admin")
    open_session(client, admin_membership.user, workspace)
    owner_membership = workspace.membership

    rebaixar = client.post(
        reverse("organizations:member_role", args=[owner_membership.public_id]),
        {"role": "agent"},
    )
    assert rebaixar.status_code == 302
    owner_membership.refresh_from_db()
    assert owner_membership.role.key == "owner"

    remover = client.post(
        reverse("organizations:member_remove", args=[owner_membership.public_id])
    )
    assert remover.status_code == 302
    assert Membership.objects.unscoped().filter(pk=owner_membership.pk).exists()


# --- Remoção e reenvio ---


def test_owner_remove_um_membro(workspace, client):
    membro = add_user_to(workspace, "removivel@x.ao", "agent")
    open_session(client, workspace.owner, workspace)

    response = client.post(
        reverse("organizations:member_remove", args=[membro.public_id])
    )

    assert response.status_code == 302
    assert not Membership.objects.unscoped().filter(pk=membro.pk).exists()


def test_nao_remove_a_si_proprio(workspace, client):
    open_session(client, workspace.owner, workspace)

    response = client.post(
        reverse("organizations:member_remove", args=[workspace.membership.public_id])
    )

    assert response.status_code == 302
    assert Membership.objects.unscoped().filter(pk=workspace.membership.pk).exists()


def test_reenviar_convite_envia_novo_email(workspace, client):
    open_session(client, workspace.owner, workspace)
    client.post(
        INVITE, {"email": "reenviar@x.ao", "full_name": "Reenviar", "role": "agent"}
    )
    assert len(mail.outbox) == 1

    membership = Membership.objects.unscoped().get(
        user__email="reenviar@x.ao", organization=workspace.organization
    )
    response = client.post(
        reverse("organizations:member_resend", args=[membership.public_id])
    )

    assert response.status_code == 302
    assert len(mail.outbox) == 2
    extrair_link_convite(mail.outbox[1].body)


def test_reenvio_para_membro_activo_e_recusado(workspace, client):
    open_session(client, workspace.owner, workspace)

    response = client.post(
        reverse("organizations:member_resend", args=[workspace.membership.public_id])
    )

    # a view só encontra memberships pendentes — activo não tem convite
    assert response.status_code == 404
    assert len(mail.outbox) == 0
