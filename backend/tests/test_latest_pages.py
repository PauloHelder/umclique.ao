"""Smoke tests dos ultimos itens de navegacao e dos fluxos adicionados na revisao."""

import pytest
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.tenants.context import tenant_context
from apps.whatsapp.models import Channel
from tests.factories import add_user_to, open_session

pytestmark = pytest.mark.django_db


def test_latest_tenant_pages_render_with_back_and_breadcrumb(client, workspace):
    open_session(client, workspace.owner, workspace)
    for path in (
        "/appointments/",
        "/knowledge/",
        "/marketing/",
        "/analytics/",
        "/billing/",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "←" in response.content.decode("utf-8")

    appointments = client.get("/appointments/")
    assert "Marcações" in appointments.content.decode("utf-8")
    marketing = client.get("/marketing/")
    assert "Calendário editorial" in marketing.content.decode("utf-8")


def test_platform_menu_page_and_channel_api_render(workspace, client):
    admin = User.objects.create_user(
        email="platform-page-admin@example.com",
        password="Senha-forte-123",
        is_platform_admin=True,
    )
    add_user_to(workspace, admin.email, "owner")
    with tenant_context(workspace.tenant):
        Channel.objects.create(tenant=workspace.tenant, name="Canal teste", type=Channel.Type.WHATSAPP)
    open_session(client, admin, workspace)
    page = client.get("/platform/channels/")
    assert page.status_code == 200
    assert "←" in page.content.decode("utf-8")

    token, _ = Token.objects.get_or_create(user=admin)
    response = client.get(
        "/api/v1/platform/channels/",
        HTTP_AUTHORIZATION=f"Token {token.key}",
    )
    assert response.status_code == 200
    assert response.json()["results"][0]["provider"] is None

