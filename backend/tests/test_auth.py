"""Autenticação — interface web (login, logout, selecção de organização, recuperação)."""

import re

import pytest
from django.core import mail
from django.db import IntegrityError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.organizations.services import ACTIVE_ORGANIZATION_SESSION_KEY
from tests.factories import DEFAULT_PASSWORD, add_user_to, make_user

pytestmark = pytest.mark.django_db

HOME = reverse("core:home")
LOGIN = reverse("accounts:login")
SELECT = reverse("accounts:select_organization")
CREATE = reverse("organizations:create")


@pytest.fixture
def login(client):
    def _login(email, password=DEFAULT_PASSWORD, **extra):
        return client.post(LOGIN, {"username": email, "password": password, **extra})

    return _login


def sign_in(client, user, organization_id=None):
    """Sessão autenticada, com organização activa opcional (a mesma que o login faria)."""
    client.force_login(user)
    if organization_id is not None:
        session = client.session
        session[ACTIVE_ORGANIZATION_SESSION_KEY] = organization_id
        session.save()


# --- Login ---


def test_login_com_uma_organizacao_entra_diretamente(client, login, workspace):
    response = login(workspace.owner.email)

    assert response.status_code == 302
    assert response.url == HOME
    assert client.session[ACTIVE_ORGANIZATION_SESSION_KEY] == workspace.organization_id

    home = client.get(HOME)
    assert home.status_code == 200
    assert workspace.organization.trading_name in home.content.decode()


def test_login_nao_distingue_maiusculas_no_email(client, login, workspace):
    assert login(workspace.owner.email.upper()).status_code == 302


def test_password_errada_nao_entra(client, login, workspace):
    response = login(workspace.owner.email, password="senha-errada-123")

    assert response.status_code == 200
    assert "Email ou palavra-passe inválidos." in response.content.decode()
    assert ACTIVE_ORGANIZATION_SESSION_KEY not in client.session
    assert "_auth_user_id" not in client.session


def test_email_inexistente_devolve_a_mesma_mensagem(client, login, workspace):
    resposta_conhecida = login(workspace.owner.email, password="senha-errada-123")
    resposta_desconhecida = login("nao-existe@example.com", password="senha-errada-123")

    assert resposta_desconhecida.status_code == resposta_conhecida.status_code == 200
    assert "Email ou palavra-passe inválidos." in resposta_desconhecida.content.decode()


def test_conta_desactivada_nao_entra(client, login, workspace):
    workspace.owner.is_active = False
    workspace.owner.save()

    response = login(workspace.owner.email)

    assert response.status_code == 200
    assert "desactivada" in response.content.decode()
    assert "_auth_user_id" not in client.session


def test_login_regista_a_data_do_ultimo_acesso(client, login, workspace):
    assert workspace.owner.last_login_at is None

    login(workspace.owner.email)

    workspace.owner.refresh_from_db()
    assert workspace.owner.last_login_at is not None
    assert abs(timezone.now() - workspace.owner.last_login_at).total_seconds() < 60


def test_utilizador_sem_organizacao_e_encaminhado_para_criar(client, login):
    user = make_user("sem-organizacao@example.com")

    response = login(user.email)

    assert response.status_code == 302
    assert response.url == CREATE


def test_utilizador_com_varias_organizacoes_escolhe(client, login, workspace, other_workspace):
    add_user_to(other_workspace, workspace.owner.email, "agent")
    user = User.objects.get(pk=workspace.owner.pk)

    response = login(user.email)

    assert response.status_code == 302
    assert response.url == SELECT
    assert ACTIVE_ORGANIZATION_SESSION_KEY not in client.session

    selecao = client.get(SELECT)
    assert selecao.status_code == 200
    corpo = selecao.content.decode()
    assert workspace.organization.trading_name in corpo
    assert other_workspace.organization.trading_name in corpo


def test_seleccionar_organizacao_define_a_sessao(client, workspace, other_workspace):
    add_user_to(other_workspace, workspace.owner.email, "agent")
    sign_in(client, workspace.owner, workspace.organization_id)

    response = client.post(SELECT, {"organization": other_workspace.organization_id})

    assert response.status_code == 302
    assert response.url == HOME
    assert client.session[ACTIVE_ORGANIZATION_SESSION_KEY] == other_workspace.organization_id
    assert other_workspace.organization.trading_name in client.get(HOME).content.decode()


def test_home_exige_autenticacao(client, workspace):
    response = client.get(HOME)

    assert response.status_code == 302
    assert response.url.startswith(LOGIN)


def test_home_sem_organizacao_activa_encaminha_para_seleccionar(client, workspace, other_workspace):
    add_user_to(other_workspace, workspace.owner.email, "agent")
    client.force_login(workspace.owner)

    response = client.get(HOME)

    assert response.status_code == 302
    assert response.url == SELECT


# --- Redireccionamento após login ---


def test_next_seguro_e_respeitado(client, login, workspace):
    response = login(workspace.owner.email, next=SELECT)

    assert response.url == SELECT


def test_next_externo_e_ignorado(client, login, workspace):
    response = login(workspace.owner.email, next="https://exemplo-malicioso.com/phishing")

    assert response.url == HOME


# --- Logout ---


def test_logout_por_post_termina_a_sessao(client, workspace):
    sign_in(client, workspace.owner, workspace.organization_id)
    assert client.get(HOME).status_code == 200

    response = client.post(reverse("accounts:logout"))

    assert response.status_code == 302
    assert "_auth_user_id" not in client.session
    assert client.get(HOME).status_code == 302


def test_logout_por_get_nao_termina_a_sessao(client, workspace):
    sign_in(client, workspace.owner, workspace.organization_id)

    assert client.get(reverse("accounts:logout")).status_code == 405
    assert client.get(HOME).status_code == 200


# --- Limite de tentativas ---


@override_settings(LOGIN_THROTTLE_ATTEMPTS=2)
def test_demasiadas_tentativas_falhadas_bloqueam_o_login(client, login, workspace):
    login(workspace.owner.email, password="errada-1")
    login(workspace.owner.email, password="errada-2")

    # Mesmo com a password certa, o terceiro pedido é recusado.
    response = login(workspace.owner.email)

    assert response.status_code == 429
    assert "Demasiadas tentativas" in response.content.decode()
    assert "_auth_user_id" not in client.session


@override_settings(LOGIN_THROTTLE_ATTEMPTS=2)
def test_o_limite_de_login_e_por_email(client, login, workspace):
    login(workspace.owner.email, password="errada-1")
    login(workspace.owner.email, password="errada-2")
    outro = make_user("outro-utilizador@example.com")

    assert login(outro.email).status_code == 302


@override_settings(LOGIN_THROTTLE_ATTEMPTS=2)
def test_login_com_sucesso_limpa_o_contador(client, login, workspace):
    login(workspace.owner.email, password="errada-1")
    assert login(workspace.owner.email).status_code == 302  # sucesso limpa o contador
    client.logout()

    login(workspace.owner.email, password="errada-2")

    # Sem o reset do sucesso anterior, esta falha deixaria o contador em 2 → bloqueio.
    assert login(workspace.owner.email).status_code == 302


# --- Recuperação de password ---


def pedir_recuperacao(client, email):
    response = client.post(reverse("accounts:password_reset"), {"email": email})
    assert response.status_code == 302
    assert response.url == reverse("accounts:password_reset_done")
    return response


def extrair_link(email_body: str) -> str:
    match = re.search(r"https?://[^\s]+/auth/password-reset/confirm/[^/\s]+/[^/\s]+/", email_body)
    assert match, "o email de recuperação não contém o link"
    return match.group(0)


def abrir_link(client, link: str) -> str:
    """O link com token redirecciona para `.../set-password/` (token guardado na sessão).

    Devolve a URL do formulário, a única que aceita o POST.
    """
    resposta = client.get(link)
    assert resposta.status_code == 302, "o link válido deve redireccionar para o formulário"
    return resposta.url


def test_recuperacao_envia_email_e_permite_alterar_a_password(client, workspace):
    pedir_recuperacao(client, workspace.owner.email)

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [workspace.owner.email]
    link = extrair_link(mail.outbox[0].body)

    url_formulario = abrir_link(client, link)
    pagina = client.get(url_formulario)
    assert pagina.status_code == 200

    nova_password = "Nova-Senha-456"
    resposta = client.post(url_formulario, {"new_password1": nova_password, "new_password2": nova_password})

    assert resposta.status_code == 302
    assert resposta.url == reverse("accounts:password_reset_complete")
    workspace.owner.refresh_from_db()
    assert workspace.owner.check_password(nova_password)
    assert not workspace.owner.check_password(DEFAULT_PASSWORD)


def test_link_de_recuperacao_so_serve_uma_vez(client, workspace):
    pedir_recuperacao(client, workspace.owner.email)
    link = extrair_link(mail.outbox[0].body)
    url_formulario = abrir_link(client, link)
    client.post(url_formulario, {"new_password1": "Nova-Senha-456", "new_password2": "Nova-Senha-456"})

    # Já usado (a password mudou, o token deixa de ser válido).
    pagina = client.get(link)
    assert pagina.status_code == 200
    assert "Link inválido" in pagina.content.decode()


def test_recuperacao_rejeita_password_fraca(client, workspace):
    pedir_recuperacao(client, workspace.owner.email)
    link = extrair_link(mail.outbox[0].body)
    url_formulario = abrir_link(client, link)

    resposta = client.post(url_formulario, {"new_password1": "12345678", "new_password2": "12345678"})

    assert resposta.status_code == 200
    workspace.owner.refresh_from_db()
    assert workspace.owner.check_password(DEFAULT_PASSWORD)


def test_recuperacao_para_email_desconhecido_nao_revela_contas(client):
    resposta = client.post(reverse("accounts:password_reset"), {"email": "nao-existe@example.com"})

    assert resposta.status_code == 302
    assert resposta.url == reverse("accounts:password_reset_done")
    assert len(mail.outbox) == 0


def test_email_duplicado_so_diferindo_em_maiusculas_e_rejeitado(workspace):
    with pytest.raises(IntegrityError):
        make_user(workspace.owner.email.upper())
