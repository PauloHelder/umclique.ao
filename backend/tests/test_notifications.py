"""Notificações in-app (Sprint 03): criação, isolamento entre tenants e marcação como lida."""

import pytest
from django.urls import reverse

from apps.notifications.models import Notification
from apps.notifications.services import notify, unread_count
from apps.organizations.models import Membership
from apps.tenants.context import tenant_context
from tests.factories import add_user_to, open_session

pytestmark = pytest.mark.django_db

LIST = reverse("notifications:list")
READ_ALL = reverse("notifications:read_all")


def _notificar(workspace, user, titulo="Aviso"):
    return notify(tenant=workspace.tenant, user=user, type="teste", title=titulo)


# --- Criação ---


def test_adicionar_membro_notifica_o_utilizador(workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user

    notificacao = Notification.objects.unscoped().get(user=agente)

    assert notificacao.tenant_id == workspace.tenant_id
    assert notificacao.title == "Foi adicionado a Empresa A"
    assert notificacao.link == "/"
    assert notificacao.read_at is None


def test_convite_pendente_nao_gera_notificacao(workspace):
    convidado = add_user_to(
        workspace, "convidado@example.com", "agent", status=Membership.Status.INVITED
    ).user

    assert not Notification.objects.unscoped().filter(user=convidado).exists()


def test_ligacao_externa_e_recusada(workspace):
    for ligacao in ("https://phishing.example/login", "//evil.example", "javascript:alert(1)"):
        with pytest.raises(ValueError):
            notify(
                tenant=workspace.tenant,
                user=workspace.owner,
                type="teste",
                title="Aviso",
                link=ligacao,
            )


# --- Isolamento ---


def test_utilizador_so_ve_as_suas_notificacoes(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    _notificar(workspace, workspace.owner, titulo="Para o owner")
    _notificar(workspace, agente, titulo="Para o agente")
    open_session(client, workspace.owner, workspace)

    conteudo = client.get(LIST).content.decode()

    assert "Para o owner" in conteudo
    assert "Para o agente" not in conteudo


def test_notificacoes_de_outra_organizacao_nao_aparecem(client, workspace, other_workspace):
    # O owner da A é também membro da B: a B notifica-o ao adicioná-lo.
    add_user_to(other_workspace, workspace.owner.email, "agent")
    open_session(client, workspace.owner, workspace)
    assert "Foi adicionado a Empresa B" not in client.get(LIST).content.decode()

    open_session(client, workspace.owner, other_workspace)
    assert "Foi adicionado a Empresa B" in client.get(LIST).content.decode()


def test_nao_se_marca_notificacao_de_outro_utilizador(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    alheia = _notificar(workspace, agente)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(reverse("notifications:read", args=[alheia.pk]))

    assert resposta.status_code == 404
    alheia.refresh_from_db()
    assert alheia.read_at is None


def test_nao_se_marca_notificacao_de_outra_organizacao(client, workspace, other_workspace):
    add_user_to(other_workspace, workspace.owner.email, "agent")
    notificacao_b = Notification.objects.unscoped().get(tenant=other_workspace.tenant)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(reverse("notifications:read", args=[notificacao_b.pk]))

    assert resposta.status_code == 404
    notificacao_b.refresh_from_db()
    assert notificacao_b.read_at is None


def test_marcar_todas_so_afecta_a_organizacao_activa(client, workspace, other_workspace):
    _notificar(workspace, workspace.owner)
    _notificar(workspace, workspace.owner)
    add_user_to(other_workspace, workspace.owner.email, "agent")  # notificação na B
    open_session(client, workspace.owner, workspace)

    client.post(READ_ALL)

    with tenant_context(workspace.tenant):
        assert unread_count(workspace.owner) == 0
    assert (
        Notification.objects.unscoped().filter(tenant=other_workspace.tenant, read_at=None).count()
        == 1
    )


# --- Contador e marcação como lida ---


def test_contador_conta_apenas_as_nao_lidas(client, workspace):
    primeira = _notificar(workspace, workspace.owner, titulo="1")
    _notificar(workspace, workspace.owner, titulo="2")
    open_session(client, workspace.owner, workspace)
    assert client.get(LIST).context["unread_count"] == 2

    client.post(reverse("notifications:read", args=[primeira.pk]))

    assert client.get(LIST).context["unread_count"] == 1


def test_marcar_por_htmx_devolve_so_o_fragmento_e_o_contador(client, workspace):
    notificacao = _notificar(workspace, workspace.owner)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        reverse("notifications:read", args=[notificacao.pk]), HTTP_HX_REQUEST="true"
    )

    assert resposta.status_code == 200
    conteudo = resposta.content.decode()
    assert f'id="notification-{notificacao.pk}"' in conteudo
    assert 'id="notification-bell"' in conteudo
    assert 'hx-swap-oob="true"' in conteudo
    assert "<html" not in conteudo
    notificacao.refresh_from_db()
    assert notificacao.read_at is not None


def test_marcar_sem_htmx_redireciona_para_a_lista(client, workspace):
    notificacao = _notificar(workspace, workspace.owner)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(reverse("notifications:read", args=[notificacao.pk]))

    assert resposta.status_code == 302
    assert resposta.url == LIST


def test_notificacoes_exigem_autenticacao(client):
    assert client.get(LIST).status_code == 302
