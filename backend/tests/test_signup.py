"""Registo público de conta e verificação de email (PRD Módulo 02)."""

import re

import pytest
from django.core import mail
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import User

pytestmark = pytest.mark.django_db

SIGNUP = reverse("accounts:signup")
LOGIN = reverse("accounts:login")


def registar(client, **overrides):
    data = {
        "full_name": "Ana Silva",
        "email": "ana@exemplo.ao",
        "password1": "Senha-forte-123",
        "password2": "Senha-forte-123",
    }
    data.update(overrides)
    return client.post(SIGNUP, data)


def test_registo_cria_conta_envia_email_de_confirmacao_e_entra(client):
    response = registar(client)

    assert response.status_code == 302
    assert response.url == reverse("organizations:create")
    user = User.objects.get(email="ana@exemplo.ao")
    assert user.full_name == "Ana Silva"
    assert user.email_verified_at is None
    assert user.check_password("Senha-forte-123")
    # sessão iniciada — segue directamente para criar a organização
    assert client.session["_auth_user_id"] == str(user.pk)
    # email de confirmação com o link
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["ana@exemplo.ao"]
    assert "verify-email" in mail.outbox[0].body


def test_registo_mostra_o_formulario(client):
    page = client.get(SIGNUP)

    assert page.status_code == 200
    corpo = page.content.decode()
    assert "Criar conta" in corpo
    assert "Repetir palavra-passe" in corpo
    assert "Já tens conta? Entra" in corpo


def test_registo_rejeita_email_duplicado(client, workspace):
    response = registar(client, email=workspace.owner.email.upper())

    assert response.status_code == 200
    assert "Já existe uma conta com este email." in response.content.decode()
    assert User.objects.filter(email__iexact=workspace.owner.email).count() == 1


def test_registo_rejeita_passwords_nao_coincidentes(client):
    response = registar(client, password2="Outra-senha-456")

    assert response.status_code == 200
    assert "As palavras-passe não coincidem." in response.content.decode()
    assert not User.objects.filter(email="ana@exemplo.ao").exists()


def test_registo_rejeita_password_fraca(client):
    response = registar(client, password1="12345678", password2="12345678")

    assert response.status_code == 200
    assert not User.objects.filter(email="ana@exemplo.ao").exists()


def extrair_link_de_confirmacao(corpo: str) -> str:
    match = re.search(r"https?://[^\s]+/auth/verify-email/[^\s]+", corpo)
    assert match, "o email de confirmação não contém o link"
    return match.group(0)


def test_link_de_confirmacao_valida_o_email(client):
    registar(client)
    link = extrair_link_de_confirmacao(mail.outbox[0].body)

    response = client.get(link)

    assert response.status_code == 302
    user = User.objects.get(email="ana@exemplo.ao")
    assert user.email_verified_at is not None


def test_link_de_confirmacao_invalido_mostra_erro(client):
    registar(client)
    client.logout()

    resposta = client.get(
        reverse("accounts:verify_email", args=["uid-falso", "token-falso"])
    )

    assert resposta.status_code == 302
    assert resposta.url == LOGIN
    user = User.objects.get(email="ana@exemplo.ao")
    assert user.email_verified_at is None


@override_settings(SIGNUP_THROTTLE_ATTEMPTS=2)
def test_registo_tem_limite_por_ip(client):
    registar(client)
    registar(client, email="outra1@exemplo.ao")
    terceiro = registar(client, email="outra2@exemplo.ao")

    assert terceiro.status_code == 429
    assert not User.objects.filter(email="outra2@exemplo.ao").exists()


def test_registo_com_sessao_encaminha_para_a_organizacao(client, workspace):
    from apps.organizations.services import ACTIVE_ORGANIZATION_SESSION_KEY

    client.force_login(workspace.owner)
    session = client.session
    session[ACTIVE_ORGANIZATION_SESSION_KEY] = workspace.organization_id
    session.save()

    response = client.get(SIGNUP)

    assert response.status_code == 302
    assert response.url == reverse("core:home")
