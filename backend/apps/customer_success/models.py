from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.db import models

from apps.core.models import TimestampedModel


class ServiceOffering(TimestampedModel):
    """Catalogo interno de servicos prestados pela operadora."""
    class Status(models.TextChoices):
        ACTIVE = 'active', 'Activo'
        INACTIVE = 'inactive', 'Inactivo'

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    name = models.CharField(max_length=120)
    service_type = models.CharField(max_length=40, default='consulting')
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class ServiceContract(TimestampedModel):
    class Status(models.TextChoices):
        PROPOSAL = 'proposal', 'Proposta'
        ACTIVE = 'active', 'Activo'
        SUSPENDED = 'suspended', 'Suspenso'
        EXPIRED = 'expired', 'Expirado'
        TERMINATED = 'terminated', 'Terminado'

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    client_organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='service_contracts')
    service_offering = models.ForeignKey(ServiceOffering, on_delete=models.SET_NULL, blank=True, null=True, related_name='contracts')
    contract_number = models.CharField(max_length=30, unique=True)
    service_type = models.CharField(max_length=40, default='implementation')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROPOSAL)
    start_date = models.DateField(blank=True, null=True)
    end_date = models.DateField(blank=True, null=True)
    value_monthly = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    value_once = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    sla_json = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.contract_number


class ImplementationProject(TimestampedModel):
    class Status(models.TextChoices):
        PLANNING = 'planning', 'Planeamento'
        ONBOARDING = 'onboarding', 'Onboarding'
        ACTIVE = 'active', 'Activo'
        DONE = 'done', 'Concluido'
        CANCELLED = 'cancelled', 'Cancelado'

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    contract = models.ForeignKey(ServiceContract, on_delete=models.CASCADE, related_name='projects')
    name = models.CharField(max_length=160)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PLANNING)
    checklist = models.JSONField(default=list, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name='cs_projects_owned')
    start_date = models.DateField(blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    completed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class SupportTicket(TimestampedModel):
    class Priority(models.TextChoices):
        LOW = 'low', 'Baixa'
        MEDIUM = 'medium', 'Media'
        HIGH = 'high', 'Alta'
        CRITICAL = 'critical', 'Critica'

    class Status(models.TextChoices):
        OPEN = 'open', 'Aberto'
        IN_PROGRESS = 'in_progress', 'Em curso'
        WAITING_CLIENT = 'waiting_client', 'A aguardar cliente'
        RESOLVED = 'resolved', 'Resolvido'
        CLOSED = 'closed', 'Fechado'

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    tenant = models.ForeignKey('tenants.Tenant', on_delete=models.SET_NULL, blank=True, null=True, related_name='support_tickets')
    contract = models.ForeignKey(ServiceContract, on_delete=models.SET_NULL, blank=True, null=True, related_name='tickets')
    client_organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE, related_name='support_tickets')
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name='requested_support_tickets')
    subject = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    sla_due_at = models.DateTimeField(blank=True, null=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name='assigned_support_tickets')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.subject


class SupportActivity(TimestampedModel):
    """Registo de intervenções/atividades no ticket."""
    ticket = models.ForeignKey(SupportTicket, on_delete=models.CASCADE, related_name='activities')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name='support_activities')
    body = models.TextField()
    is_internal = models.BooleanField(default=True)

    class Meta:
        ordering = ['created_at']


class InternalTask(TimestampedModel):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pendente'
        IN_PROGRESS = 'in_progress', 'Em curso'
        DONE = 'done', 'Concluida'
        CANCELLED = 'cancelled', 'Cancelada'

    class Priority(models.TextChoices):
        LOW = 'low', 'Baixa'
        MEDIUM = 'medium', 'Media'
        HIGH = 'high', 'Alta'

    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    tenant = models.ForeignKey('tenants.Tenant', on_delete=models.SET_NULL, blank=True, null=True, related_name='internal_cs_tasks')
    project = models.ForeignKey(ImplementationProject, on_delete=models.SET_NULL, blank=True, null=True, related_name='tasks')
    contract = models.ForeignKey(ServiceContract, on_delete=models.SET_NULL, blank=True, null=True, related_name='internal_tasks')
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name='assigned_internal_cs_tasks')
    due_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.MEDIUM)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True, related_name='created_internal_cs_tasks')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title
