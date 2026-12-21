"""Sprint 14 - Customer Success & Service Management."""

import pytest
from rest_framework.authtoken.models import Token

from apps.customer_success import services
from apps.customer_success.models import SupportTicket
from apps.platform_admin.models import AuditLog
from tests.factories import make_user

pytestmark = pytest.mark.django_db


def platform_headers(user):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_AUTHORIZATION": f"Token {token.key}"}


def test_service_contracts_and_support_flow(workspace):
    admin = make_user('cs-admin@x.ao', is_platform_admin=True)
    offering = services.create_service_offering(actor=admin, name='Implementacao', service_type='implementation')
    contract = services.create_contract(actor=admin, organization=workspace.organization, contract_number='CTR-001', service_offering=offering, sla_json={'high': 2})

    assert contract.service_offering_id == offering.id
    assert contract.client_organization_id == workspace.organization.id

    project = services.create_project(actor=admin, contract=contract, name='Onboarding Cliente', status='onboarding')
    ticket = services.create_ticket(actor=admin, organization=workspace.organization, subject='Ajuda', priority=SupportTicket.Priority.HIGH, contract=contract)
    activity = services.add_ticket_activity(actor=admin, ticket=ticket, body='Contacto inicial', is_internal=True)
    ticket = services.update_ticket_status(actor=admin, ticket=ticket, status=SupportTicket.Status.IN_PROGRESS)

    assert project.status == 'onboarding'
    assert ticket.status == SupportTicket.Status.IN_PROGRESS
    assert ticket.sla_due_at is not None
    assert activity.is_internal is True
    assert AuditLog.objects.filter(action__startswith='cs.').count() >= 4


def test_internal_info_protected(workspace, client):
    token, _ = Token.objects.get_or_create(user=workspace.owner)
    headers = {"HTTP_AUTHORIZATION": f"Token {token.key}"}
    resp = client.get('/api/v1/platform/cs/contracts/', **headers)
    assert resp.status_code == 403


def test_customer_success_team_can_manage_internal_data_but_not_platform_admin(workspace, client):
    staff = make_user("customer-success-staff@x.ao", is_customer_success_staff=True)
    headers = platform_headers(staff)
    response = client.get("/api/v1/platform/cs/contracts/", **headers)
    assert response.status_code == 200

    forbidden = client.get("/api/v1/platform/metrics/", **headers)
    assert forbidden.status_code == 403

    from django.test import Client

    web_client = Client()
    web_client.force_login(staff)
    page = web_client.get("/platform/cs/")
    assert page.status_code == 200
    assert "Customer Success" in page.content.decode("utf-8")


def test_cs_api_create_contract_ticket_task(workspace, client):
    admin = make_user('cs-admin2@x.ao', is_platform_admin=True)
    headers = platform_headers(admin)

    svc = client.post('/api/v1/platform/cs/services/', data={'name': 'Suporte', 'service_type': 'managed_whatsapp'}, content_type='application/json', **headers)
    assert svc.status_code == 201
    offering_id = svc.json()['public_id']

    contract = client.post('/api/v1/platform/cs/contracts/', data={'client_organization': str(workspace.organization.public_id), 'contract_number': 'CTR-API-1', 'service_offering': offering_id}, content_type='application/json', **headers)
    assert contract.status_code == 201
    contract_id = contract.json()['public_id']

    ticket = client.post('/api/v1/platform/cs/tickets/', data={'client_organization': str(workspace.organization.public_id), 'contract': contract_id, 'subject': 'Falha no envio', 'priority': 'high'}, content_type='application/json', **headers)
    assert ticket.status_code == 201
    ticket_id = ticket.json()['public_id']

    act = client.post(f'/api/v1/platform/cs/tickets/{ticket_id}/activities/', data={'body': 'Intervencao feita', 'is_internal': True}, content_type='application/json', **headers)
    assert act.status_code == 201

    task = client.post('/api/v1/platform/cs/tasks/', data={'title': 'Configurar canal', 'contract': contract_id}, content_type='application/json', **headers)
    assert task.status_code == 201
