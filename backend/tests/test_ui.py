"""Sprint 03 — layout, dashboard, navegação por permissões, dados da organização e componentes."""

import re

import pytest
from django.template import TemplateSyntaxError
from django.urls import reverse

from apps.core.templatetags.ui_tags import icon
from apps.organizations.models import Membership, Organization
from tests.factories import add_user_to, make_user, open_session

pytestmark = pytest.mark.django_db

HOME = reverse("core:home")
SETTINGS = reverse("organizations:settings")
LOGIN = reverse("accounts:login")


# --- Layout e design system ---


def test_paginas_de_autenticacao_carregam_o_design_system(client):
    resposta = client.get(LOGIN)

    assert resposta.status_code == 200
    conteudo = resposta.content.decode()
    assert "/static/css/app.css" in conteudo
    assert "/static/vendor/htmx.min.js" in conteudo
    assert "/static/vendor/alpine.min.js" in conteudo


def test_dashboard_mostra_o_shell_e_a_pagina_activa(client, workspace):
    open_session(client, workspace.owner, workspace)

    resposta = client.get(HOME)

    assert resposta.status_code == 200
    conteudo = resposta.content.decode()
    assert 'id="menu-principal"' in conteudo
    assert workspace.organization.trading_name in conteudo
    assert 'aria-current="page"' in conteudo


def test_topbar_mostra_organizacao_utilizador_e_terminar_sessao(client, workspace):
    open_session(client, workspace.owner, workspace)

    conteudo = client.get(HOME).content.decode()
    topbar = re.search(r"<header.*?</header>", conteudo, re.DOTALL).group(0)

    assert workspace.organization.trading_name in topbar
    assert workspace.owner.email in topbar
    assert f'action="{reverse("accounts:logout")}"' in topbar
    assert 'name="csrfmiddlewaretoken"' in topbar


def test_owner_ve_todos_os_itens_do_menu(client, workspace):
    open_session(client, workspace.owner, workspace)

    conteudo = client.get(HOME).content.decode()

    assert f'href="{SETTINGS}"' in conteudo
    assert f'href="{reverse("notifications:list")}"' in conteudo


def test_agente_nao_ve_o_item_organizacao_nem_o_cartao_de_edicao(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    resposta = client.get(HOME)

    assert resposta.status_code == 200
    conteudo = resposta.content.decode()
    assert f'href="{SETTINGS}"' not in conteudo
    assert "Dashboard" in conteudo  # o que o agente pode ver continua disponível


# --- Dashboard: só números reais ---


def test_dashboard_conta_membros_e_convites_da_organizacao(client, workspace):
    add_user_to(workspace, "agente-1@example.com", "agent")
    add_user_to(workspace, "agente-2@example.com", "agent", status=Membership.Status.INVITED)
    open_session(client, workspace.owner, workspace)

    resposta = client.get(HOME)

    assert resposta.context["active_members"] == 2  # owner + agente-1
    assert resposta.context["invited_members"] == 1


def test_dashboard_nao_conta_membros_de_outra_organizacao(client, workspace, other_workspace):
    add_user_to(other_workspace, "a-agent@example.com", "agent")
    add_user_to(other_workspace, "b-agent@example.com", "agent")
    open_session(client, workspace.owner, workspace)

    resposta = client.get(HOME)

    assert resposta.context["active_members"] == 1


def test_agente_nao_recebe_contagens_de_membros(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    resposta = client.get(HOME)

    assert resposta.context["show_members"] is False
    assert "Membros activos" not in resposta.content.decode()


def test_organizacao_nova_mostra_estados_vazios_sem_dados_ficticios(client, workspace):
    open_session(client, workspace.owner, workspace)

    conteudo = client.get(HOME).content.decode()

    assert "Sem notificações" in conteudo
    assert "Activa" in conteudo  # estado real da organização
    assert "%" not in conteudo  # sem variações percentuais inventadas


def test_nome_da_organizacao_e_escapado(client, workspace):
    workspace.organization.trading_name = "<script>alert(1)</script>"
    workspace.organization.save()
    open_session(client, workspace.owner, workspace)

    conteudo = client.get(HOME).content.decode()

    assert "<script>alert(1)</script>" not in conteudo
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in conteudo


# --- Dados da organização: permissões ---


def test_owner_ve_os_dados_da_organizacao(client, workspace):
    open_session(client, workspace.owner, workspace)

    resposta = client.get(SETTINGS)

    assert resposta.status_code == 200
    assert resposta.context["can_update"] is True
    conteudo = resposta.content.decode()
    assert 'name="trading_name"' in conteudo
    assert "Razão social" in conteudo


def test_criar_organizacao_sem_nif_pela_web(client):
    client.force_login(make_user("novo@example.com"))

    resposta = client.post(
        reverse("organizations:create"),
        {
            "legal_name": "Nova Lda",
            "trading_name": "",
            "nif": "",
            "email": "nova@example.com",
            "phone": "",
            "address": "",
            "country": "AO",
            "segment": "other",
            "website": "",
        },
    )

    assert resposta.status_code == 302
    assert Organization.objects.unscoped().filter(legal_name="Nova Lda", nif=None).exists()


def test_agente_nao_acede_aos_dados_da_organizacao(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    assert client.get(SETTINGS).status_code == 403


def test_agente_nao_consegue_alterar_os_dados_da_organizacao(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    resposta = client.post(SETTINGS, _dados_validos(trading_name="Alterado pelo agente"))

    assert resposta.status_code == 403
    workspace.organization.refresh_from_db()
    assert workspace.organization.trading_name == "Empresa A"


def test_owner_altera_os_dados_da_organizacao(client, workspace):
    open_session(client, workspace.owner, workspace)

    resposta = client.post(SETTINGS, _dados_validos(trading_name="Nome Novo"))

    assert resposta.status_code == 302
    assert resposta.url == SETTINGS
    workspace.organization.refresh_from_db()
    assert workspace.organization.trading_name == "Nome Novo"
    assert "Dados da organização guardados." in client.get(SETTINGS).content.decode()


def test_alterar_dados_nao_toca_noutra_organizacao(client, workspace, other_workspace):
    open_session(client, workspace.owner, workspace)

    client.post(SETTINGS, _dados_validos(trading_name="Só a A"))

    other_workspace.organization.refresh_from_db()
    assert other_workspace.organization.trading_name == "Empresa B"


def test_nif_invalido_mostra_erro_no_formulario(client, workspace):
    open_session(client, workspace.owner, workspace)

    resposta = client.post(SETTINGS, _dados_validos(phone="923456789"))

    assert resposta.status_code == 200
    assert "formato internacional" in resposta.content.decode()


def _dados_validos(**alteracoes):
    dados = {
        "legal_name": "Empresa A, Lda",
        "trading_name": "Empresa A",
        "nif": "",
        "email": "contacto@empresa-a.ao",
        "phone": "",
        "address": "",
        "country": "AO",
        "segment": "other",
        "website": "",
    }
    dados.update(alteracoes)
    return dados


# --- Componentes ---


def test_icone_herda_a_classe_e_nao_repete_atributos():
    html = str(icon("bell", "size-4 text-accent"))

    assert '<svg class="size-4 text-accent" aria-hidden="true" focusable="false"' in html
    assert html.count("class=") == 1
    assert html.count(' width="') == 0


def test_icone_inexistente_falha_de_imediato():
    with pytest.raises(TemplateSyntaxError):
        icon("nao-existe")
