"""Layout do sprint: formulários em off-canvas, menu Organização no topo e inbox estilo WhatsApp."""

import pytest
from django.urls import reverse

from tests.factories import open_session

pytestmark = pytest.mark.django_db


FORM_URLS = [
    "appointments:service_create",
    "appointments:professional_create",
    "appointments:availability_create",
    "appointments:appointment_create",
    "crm:contact_create",
    "crm:lead_create",
    "crm:task_create",
    "knowledge:kb_create",
    "knowledge:agent_create",
    "automation:workflow_create",
    "marketing:list_create",
    "marketing:segment_create",
    "marketing:campaign_create",
    "marketing:content_create",
    "whatsapp:channel_create",
]


def test_formularios_abrem_em_offcanvas(client, workspace):
    """Todos os formulários de criação abrem num painel deslizante (off-canvas)."""
    open_session(client, workspace.owner, workspace)

    for name in FORM_URLS:
        response = client.get(reverse(name))
        assert response.status_code == 200, name
        html = response.content.decode()
        assert 'role="dialog"' in html, name
        assert "w-[720px]" in html, name
        assert 'aria-label="Fechar formulário"' in html, name


def test_menu_organizacao_no_topbar_e_fora_da_sidebar(client, workspace):
    """Organização e Equipa passam do menu lateral para o menu superior."""
    open_session(client, workspace.owner, workspace)

    response = client.get(reverse("core:home"))
    html = response.content.decode()
    assert response.status_code == 200

    # Menu superior: dropdown com Organização e Equipa.
    assert 'aria-haspopup="menu"' in html
    assert reverse("organizations:settings") in html
    assert reverse("organizations:team") in html

    # Sidebar: já não contém esses itens.
    start = html.index('<aside id="menu-principal"')
    end = html.index("</aside>", start)
    sidebar_html = html[start:end]
    assert reverse("organizations:settings") not in sidebar_html
    assert reverse("organizations:team") not in sidebar_html
    assert reverse("inbox:conversation_list") in sidebar_html


def test_inbox_x_data_alpine_sem_aspas_que_quebram_o_atributo(client, workspace):
    """Regressão: `\\"` dentro de `x-data` truncava o atributo HTML e rebentava o Alpine.

    O painel de contexto deixava de abrir/fechar e a consola mostrava erro de sintaxe.
    """
    from html.parser import HTMLParser

    from tests.test_inbox import make_channel, make_conversation

    channel = make_channel(workspace)
    _, conversation = make_conversation(workspace, channel=channel)
    open_session(client, workspace.owner, workspace)

    response = client.get(
        reverse("inbox:conversation_detail", args=[conversation.public_id])
    )
    html = response.content.decode()
    assert response.status_code == 200
    assert '\\"' not in html, "não pode haver aspas escapadas dentro de atributos HTML"

    class XDataCollector(HTMLParser):
        def __init__(self):
            super().__init__()
            self.x_data = ""

        def handle_starttag(self, tag, attrs):
            for key, value in attrs:
                if key == "x-data" and value and "trapFocus" in value:
                    self.x_data = value

    collector = XDataCollector()
    collector.feed(html)
    assert collector.x_data, "atributo x-data completo não encontrado (estava truncado?)"
    assert "contextOpen" in collector.x_data
    assert "trapFocus" in collector.x_data
    assert collector.x_data.rstrip().endswith("}")


def test_inbox_com_visual_tipo_whatsapp(client, workspace):
    """Lista de conversas e conversa com avatares, online, bolhas e ticks de entrega."""
    from tests.test_inbox import add_message, make_channel, make_conversation

    channel = make_channel(workspace)
    contact, conversation = make_conversation(workspace, channel=channel)
    add_message(workspace, conversation, "Olá, tudo bem?")
    add_message(
        workspace,
        conversation,
        "Tudo certo, obrigado!",
        direction="outbound",
    )
    open_session(client, workspace.owner, workspace)

    listing = client.get(reverse("inbox:conversation_list"))
    listing_html = listing.content.decode()
    assert listing.status_code == 200
    assert "Lista de conversas" in listing_html
    # Avatar com iniciais do contacto.
    initials = "".join(part[0] for part in contact.full_name.split()[:2]).upper()
    assert initials in listing_html

    detail = client.get(reverse("inbox:conversation_detail", args=[conversation.public_id]))
    html = detail.content.decode()
    assert detail.status_code == 200
    assert "online" in html
    assert "bg-neutral-bg" in html
    assert "rounded-tl-sm" in html
    assert "rounded-tr-sm" in html
    assert "✓" in html
    assert "Escreve a resposta ao contacto" in html
