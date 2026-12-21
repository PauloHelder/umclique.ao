from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api.pagination import StandardPagination
from apps.organizations.models import Organization

from . import services
from .models import (
    ImplementationProject,
    InternalTask,
    ServiceContract,
    ServiceOffering,
    SupportTicket,
)


class CustomerSuccessStaffOnly(IsAuthenticated):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and (
            getattr(request.user, "is_platform_admin", False)
            or getattr(request.user, "is_customer_success_staff", False)
        )


def _err(exc):
    if isinstance(exc, DjangoPermissionDenied):
        return Response({'error': {'code': 'forbidden', 'message': str(exc), 'details': {}}}, status=403)
    return Response({'error': {'code': 'validation_error', 'message': list(getattr(exc,'messages',[str(exc)])), 'details': {}}}, status=400)


class ServiceOfferingAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]
    def get(self, request):
        qs = ServiceOffering.objects.all().order_by('name')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(o.public_id), 'name': o.name, 'service_type': o.service_type, 'status': o.status} for o in page])
    def post(self, request):
        try:
            obj = services.create_service_offering(actor=request.user, name=request.data.get('name'), service_type=request.data.get('service_type','consulting'), description=request.data.get('description',''))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(obj.public_id), 'name': obj.name}, status=201)


class ContractAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]
    def get(self, request):
        qs = ServiceContract.objects.select_related('client_organization','service_offering').order_by('-created_at')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(o.public_id), 'contract_number': o.contract_number, 'status': o.status, 'service_type': o.service_type, 'client': str(o.client_organization.public_id), 'service_offering': str(o.service_offering.public_id) if o.service_offering_id else None} for o in page])
    def post(self, request):
        org = get_object_or_404(Organization._base_manager, public_id=request.data.get('client_organization'))
        offering = None
        if request.data.get('service_offering'):
            offering = get_object_or_404(ServiceOffering, public_id=request.data.get('service_offering'))
        try:
            obj = services.create_contract(actor=request.user, organization=org, contract_number=request.data.get('contract_number'), service_type=request.data.get('service_type','implementation'), service_offering=offering, sla_json=request.data.get('sla_json') or {}, notes=request.data.get('notes',''))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(obj.public_id), 'contract_number': obj.contract_number, 'status': obj.status}, status=201)


class ProjectAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]
    def get(self, request):
        qs = ImplementationProject.objects.select_related('contract').order_by('-created_at')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(o.public_id), 'name': o.name, 'status': o.status, 'contract': str(o.contract.public_id)} for o in page])
    def post(self, request):
        contract = get_object_or_404(ServiceContract, public_id=request.data.get('contract'))
        try:
            obj = services.create_project(actor=request.user, contract=contract, name=request.data.get('name'), status=request.data.get('status', ImplementationProject.Status.PLANNING), checklist=request.data.get('checklist') or [])
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(obj.public_id), 'name': obj.name, 'status': obj.status}, status=201)


class ProjectStatusAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]
    def patch(self, request, public_id):
        project = get_object_or_404(ImplementationProject, public_id=public_id)
        try:
            obj = services.update_project_status(actor=request.user, project=project, status=request.data.get('status'))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(obj.public_id), 'status': obj.status})


class TicketAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]
    def get(self, request):
        qs = SupportTicket.objects.select_related('client_organization','contract').order_by('-created_at')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(o.public_id), 'subject': o.subject, 'status': o.status, 'priority': o.priority, 'client': str(o.client_organization.public_id), 'sla_due_at': o.sla_due_at} for o in page])
    def post(self, request):
        org = get_object_or_404(Organization._base_manager, public_id=request.data.get('client_organization'))
        contract = None
        if request.data.get('contract'):
            contract = get_object_or_404(ServiceContract, public_id=request.data.get('contract'))
        try:
            obj = services.create_ticket(actor=request.user, organization=org, subject=request.data.get('subject'), description=request.data.get('description',''), priority=request.data.get('priority', SupportTicket.Priority.MEDIUM), contract=contract)
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(obj.public_id), 'subject': obj.subject, 'status': obj.status, 'sla_due_at': obj.sla_due_at}, status=201)


class TicketStatusAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]
    def patch(self, request, public_id):
        ticket = get_object_or_404(SupportTicket, public_id=public_id)
        try:
            obj = services.update_ticket_status(actor=request.user, ticket=ticket, status=request.data.get('status'))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(obj.public_id), 'status': obj.status})


class TicketActivityAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]

    def get(self, request, public_id):
        ticket = get_object_or_404(SupportTicket, public_id=public_id)
        activities = ticket.activities.select_related("actor").all()
        return Response(
            [
                {
                    "id": activity.pk,
                    "body": activity.body,
                    "is_internal": activity.is_internal,
                    "actor": getattr(activity.actor, "full_name", None),
                    "created_at": activity.created_at,
                }
                for activity in activities
            ]
        )

    def post(self, request, public_id):
        ticket = get_object_or_404(SupportTicket, public_id=public_id)
        try:
            obj = services.add_ticket_activity(actor=request.user, ticket=ticket, body=request.data.get('body'), is_internal=request.data.get('is_internal', True))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'id': obj.id, 'is_internal': obj.is_internal, 'created_at': obj.created_at}, status=201)


class InternalTaskAPIView(APIView):
    permission_classes = [CustomerSuccessStaffOnly]
    def get(self, request):
        qs = InternalTask.objects.order_by('-created_at')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(o.public_id), 'title': o.title, 'status': o.status, 'priority': o.priority} for o in page])
    def post(self, request):
        contract = None
        project = None
        if request.data.get('contract'):
            contract = get_object_or_404(ServiceContract, public_id=request.data.get('contract'))
        if request.data.get('project'):
            project = get_object_or_404(ImplementationProject, public_id=request.data.get('project'))
        try:
            obj = services.create_internal_task(actor=request.user, title=request.data.get('title'), description=request.data.get('description',''), project=project, contract=contract, priority=request.data.get('priority', InternalTask.Priority.MEDIUM))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(obj.public_id), 'title': obj.title, 'status': obj.status}, status=201)
