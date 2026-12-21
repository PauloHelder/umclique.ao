"""Smoke e isolamento da API CRM."""

import pytest
from rest_framework.authtoken.models import Token

from apps.crm.models import Contact, Lead, Task
from apps.crm.services import add_note
from apps.tenants.context import tenant_context
from tests.factories import add_user_to

pytestmark = pytest.mark.django_db


def api_auth(user, workspace):
    token, _ = Token.objects.get_or_create(user=user)
    return {
        "HTTP_AUTHORIZATION": f"Token {token.key}",
        "HTTP_X_ORGANIZATION_ID": str(workspace.public_id),
    }


def test_contact_lead_task_api_crud_and_timeline(workspace, client):
    headers = api_auth(workspace.owner, workspace)
    created = client.post(
        "/api/v1/contacts/",
        data={"first_name": "Aida", "phone": "+244900501", "email": "aida@example.com"},
        content_type="application/json",
        **headers,
    )
    assert created.status_code == 201
    contact_id = created.json()["public_id"]

    updated = client.patch(
        f"/api/v1/contacts/{contact_id}/",
        data={"company": "Empresa A"},
        content_type="application/json",
        **headers,
    )
    assert updated.status_code == 200
    assert updated.json()["company"] == "Empresa A"

    with tenant_context(workspace.tenant):
        contact = Contact.objects.get(public_id=contact_id)
        add_note(tenant=workspace.tenant, contact=contact, text="Primeiro contacto", actor=workspace.owner)
    timeline = client.get(f"/api/v1/contacts/{contact_id}/timeline/", **headers)
    assert timeline.status_code == 200
    assert timeline.json()["count"] >= 3
    assert any("Primeiro contacto" in item["description"] for item in timeline.json()["results"])

    lead = client.post(
        "/api/v1/leads/",
        data={"title": "Oportunidade", "contact": contact_id, "status": "new"},
        content_type="application/json",
        **headers,
    )
    assert lead.status_code == 201
    lead_id = lead.json()["public_id"]
    lead_update = client.patch(
        f"/api/v1/leads/{lead_id}/",
        data={"status": "converted"},
        content_type="application/json",
        **headers,
    )
    assert lead_update.status_code == 200
    assert lead_update.json()["status"] == Lead.Status.CONVERTED

    task = client.post(
        "/api/v1/tasks/",
        data={"title": "Ligar ao cliente", "contact": contact_id, "priority": "high"},
        content_type="application/json",
        **headers,
    )
    assert task.status_code == 201
    task_id = task.json()["public_id"]
    task_update = client.patch(
        f"/api/v1/tasks/{task_id}/",
        data={"status": "done"},
        content_type="application/json",
        **headers,
    )
    assert task_update.status_code == 200
    assert task_update.json()["status"] == Task.Status.DONE


def test_crm_api_tenant_isolation_and_agent_contact_scope(workspace, other_workspace, client):
    headers_a = api_auth(workspace.owner, workspace)
    created = client.post(
        "/api/v1/contacts/",
        data={"first_name": "Aida", "phone": "+244900502"},
        content_type="application/json",
        **headers_a,
    )
    assert created.status_code == 201
    contact_id = created.json()["public_id"]

    headers_b = api_auth(other_workspace.owner, other_workspace)
    assert client.get(f"/api/v1/contacts/{contact_id}/", **headers_b).status_code == 404

    agent_membership = add_user_to(workspace, "crm-api-agent@example.com", "agent")
    headers_agent = api_auth(agent_membership.user, workspace)
    response = client.get("/api/v1/contacts/", **headers_agent)
    assert response.status_code == 200
    assert response.json()["count"] == 0

