"""Serviços de Customer Success & Service Management (Sprint 14)."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.organizations.models import Organization
from apps.platform_admin.services import log_cs_action, require_customer_success_staff

from .models import (
    ImplementationProject,
    InternalTask,
    ServiceContract,
    ServiceOffering,
    SupportActivity,
    SupportTicket,
)


def _sla_due_at(contract: ServiceContract | None, priority: str):
    hours_map = {'critical': 4, 'high': 8, 'medium': 24, 'low': 72}
    if contract and isinstance(contract.sla_json, dict):
        custom = contract.sla_json.get(priority) or contract.sla_json.get(f'{priority}_hours')
        if custom:
            try:
                return timezone.now() + timedelta(hours=float(custom))
            except (TypeError, ValueError):
                pass
    return timezone.now() + timedelta(hours=hours_map.get(priority, 24))


@transaction.atomic
def create_service_offering(*, actor, name, service_type='consulting', description=''):
    require_customer_success_staff(actor)
    name = str(name or '').strip()
    if not name:
        raise ValidationError('Nome do servico e obrigatorio.')
    if service_type not in {'implementation', 'managed_whatsapp', 'marketing', 'consulting', 'training'}:
        raise ValidationError('Tipo de servico invalido.')
    obj = ServiceOffering.objects.create(name=name, service_type=service_type, description=str(description or ''))
    log_cs_action(actor=actor, action='cs.service_offering.created', target_type='service_offering', target_id=str(obj.public_id), metadata={'name': name})
    return obj


@transaction.atomic
def create_contract(*, actor, organization: Organization, contract_number, service_type='implementation', status=ServiceContract.Status.PROPOSAL, service_offering=None, start_date=None, end_date=None, value_monthly=0, value_once=0, sla_json=None, notes=''):
    require_customer_success_staff(actor)
    contract_number = str(contract_number or '').strip()
    if not contract_number:
        raise ValidationError('Numero de contrato e obrigatorio.')
    if status not in ServiceContract.Status.values:
        raise ValidationError('Estado de contrato invalido.')
    if start_date and end_date and end_date < start_date:
        raise ValidationError('A data de fim do contrato tem de ser posterior a data de inicio.')
    if service_type not in {'implementation', 'managed_whatsapp', 'marketing', 'consulting', 'training'}:
        raise ValidationError('Tipo de servico invalido.')
    if ServiceContract.objects.filter(contract_number=contract_number).exists():
        raise ValidationError('Ja existe um contrato com este numero.')
    if service_offering and service_offering.status != ServiceOffering.Status.ACTIVE:
        raise ValidationError('Servico inactivo.')
    obj = ServiceContract.objects.create(
        client_organization=organization, service_offering=service_offering, contract_number=contract_number,
        service_type=service_type, status=status, start_date=start_date, end_date=end_date,
        value_monthly=value_monthly, value_once=value_once, sla_json=sla_json or {}, notes=str(notes or ''),
    )
    log_cs_action(actor=actor, action='cs.contract.created', target_type='service_contract', target_id=str(obj.public_id), organization=organization, tenant=organization.tenant, metadata={'contract_number': contract_number})
    return obj


@transaction.atomic
def create_project(*, actor, contract: ServiceContract, name, status=ImplementationProject.Status.PLANNING, checklist=None, owner=None, start_date=None, due_date=None):
    require_customer_success_staff(actor)
    name = str(name or '').strip()
    if not name:
        raise ValidationError('Nome do projecto e obrigatorio.')
    if status not in ImplementationProject.Status.values:
        raise ValidationError('Estado de projecto invalido.')
    if start_date and due_date and due_date < start_date:
        raise ValidationError('O prazo do projecto tem de ser posterior a data de inicio.')
    obj = ImplementationProject.objects.create(contract=contract, name=name, status=status, checklist=checklist or [], owner=owner, start_date=start_date, due_date=due_date)
    log_cs_action(actor=actor, action='cs.project.created', target_type='implementation_project', target_id=str(obj.public_id), organization=contract.client_organization, tenant=contract.client_organization.tenant, metadata={'name': name, 'contract': contract.contract_number})
    return obj


@transaction.atomic
def update_project_status(*, actor, project: ImplementationProject, status):
    require_customer_success_staff(actor)
    allowed = {c for c, _ in ImplementationProject.Status.choices}
    if status not in allowed:
        raise ValidationError('Estado invalido.')
    old = project.status
    project.status = status
    if status == ImplementationProject.Status.DONE:
        project.completed_at = timezone.now()
    project.save(update_fields=['status', 'completed_at', 'updated_at'])
    log_cs_action(actor=actor, action='cs.project.status_changed', target_type='implementation_project', target_id=str(project.public_id), metadata={'from': old, 'to': status})
    return project


@transaction.atomic
def create_ticket(*, actor, organization: Organization, subject, description='', priority=SupportTicket.Priority.MEDIUM, contract=None, requester=None, assigned_to=None):
    require_customer_success_staff(actor)
    subject = str(subject or '').strip()
    if not subject:
        raise ValidationError('Assunto e obrigatorio.')
    if contract and contract.client_organization_id != organization.pk:
        raise ValidationError('Contrato nao pertence ao cliente.')
    if priority not in SupportTicket.Priority.values:
        raise ValidationError('Prioridade de ticket invalida.')
    ticket = SupportTicket.objects.create(
        tenant=organization.tenant, contract=contract, client_organization=organization, requester=requester,
        subject=subject, description=str(description or ''), priority=priority, status=SupportTicket.Status.OPEN,
        sla_due_at=_sla_due_at(contract, priority), assigned_to=assigned_to,
    )
    log_cs_action(actor=actor, action='cs.ticket.created', target_type='support_ticket', target_id=str(ticket.public_id), organization=organization, tenant=organization.tenant, metadata={'subject': subject, 'priority': priority})
    return ticket


@transaction.atomic
def add_ticket_activity(*, actor, ticket: SupportTicket, body, is_internal=True):
    require_customer_success_staff(actor)
    body = str(body or '').strip()
    if not body:
        raise ValidationError('Registo de intervencao vazio.')
    activity = SupportActivity.objects.create(ticket=ticket, actor=actor, body=body, is_internal=bool(is_internal))
    log_cs_action(actor=actor, action='cs.ticket.activity_added', target_type='support_ticket', target_id=str(ticket.public_id), metadata={'activity_id': activity.id, 'internal': bool(is_internal)})
    return activity


@transaction.atomic
def update_ticket_status(*, actor, ticket: SupportTicket, status, assigned_to=None):
    require_customer_success_staff(actor)
    allowed = {c for c, _ in SupportTicket.Status.choices}
    if status not in allowed:
        raise ValidationError('Estado invalido.')
    old = ticket.status
    ticket.status = status
    if assigned_to is not None:
        ticket.assigned_to = assigned_to
    ticket.save(update_fields=['status', 'assigned_to', 'updated_at'])
    log_cs_action(actor=actor, action='cs.ticket.status_changed', target_type='support_ticket', target_id=str(ticket.public_id), metadata={'from': old, 'to': status})
    return ticket


@transaction.atomic
def create_internal_task(*, actor, title, description='', project=None, contract=None, assignee=None, due_at=None, priority=InternalTask.Priority.MEDIUM):
    require_customer_success_staff(actor)
    title = str(title or '').strip()
    if not title:
        raise ValidationError('Titulo e obrigatorio.')
    if project and contract and project.contract_id != contract.pk:
        raise ValidationError('O projecto nao pertence ao contrato indicado.')
    if contract is None and project is not None:
        contract = project.contract
    if priority not in InternalTask.Priority.values:
        raise ValidationError('Prioridade de tarefa invalida.')
    tenant = getattr(getattr(contract, 'client_organization', None), 'tenant', None)
    obj = InternalTask.objects.create(project=project, contract=contract, title=title, description=str(description or ''), assignee=assignee, due_at=due_at, priority=priority, created_by=actor, tenant=tenant)
    log_cs_action(actor=actor, action='cs.task.created', target_type='internal_task', target_id=str(obj.public_id), metadata={'title': title})
    return obj


@transaction.atomic
def update_internal_task_status(*, actor, task: InternalTask, status):
    require_customer_success_staff(actor)
    allowed = {c for c, _ in InternalTask.Status.choices}
    if status not in allowed:
        raise ValidationError('Estado invalido.')
    old = task.status
    task.status = status
    task.save(update_fields=['status', 'updated_at'])
    log_cs_action(actor=actor, action='cs.task.status_changed', target_type='internal_task', target_id=str(task.public_id), metadata={'from': old, 'to': status})
    return task
