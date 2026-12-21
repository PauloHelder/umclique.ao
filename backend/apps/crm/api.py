"""API REST do CRM: contactos, leads, tarefas e linha temporal."""

import uuid

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.core.api.pagination import StandardPagination
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from apps.organizations.models import Membership
from apps.tenants.exceptions import TenantError

from . import services
from .models import Activity, Contact, ContactTag, Lead, Task


def _error(exc):
    if isinstance(exc, DjangoPermissionDenied):
        return Response(
            {"error": {"code": "permission_denied", "message": str(exc), "details": {}}},
            status=403,
        )
    if isinstance(exc, TenantError):
        return Response(
            {"error": {"code": "tenant_mismatch", "message": "Recurso nao encontrado.", "details": {}}},
            status=404,
        )
    if isinstance(exc, ValidationError):
        return Response(
            {"error": {"code": "validation_error", "message": "Dados invalidos.", "details": exc.detail}},
            status=400,
        )
    return Response(
        {
            "error": {
                "code": "validation_error",
                "message": list(getattr(exc, "messages", [str(exc)])),
                "details": {},
            }
        },
        status=400,
    )


def _parse_datetime(raw, label):
    if raw in (None, ""):
        return None
    value = parse_datetime(str(raw))
    if value is None:
        raise ValidationError({label: ["Usa uma data ISO 8601."]})
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.get_current_timezone())
    return value


def _contact_queryset(request):
    queryset = Contact.objects.filter(tenant=request.tenant).select_related("owner").prefetch_related("tags")
    return services.scoped_contacts(queryset, request.user, request.membership)


def _lead_queryset(request):
    queryset = Lead.objects.filter(tenant=request.tenant).select_related("contact", "owner")
    return services.scoped_leads(queryset, request.user, request.membership)


def _task_queryset(request):
    queryset = Task.objects.filter(tenant=request.tenant).select_related("contact", "assignee", "created_by")
    return services.scoped_tasks(queryset, request.user, request.membership)


def _contact_data(contact):
    return {
        "public_id": str(contact.public_id),
        "first_name": contact.first_name,
        "last_name": contact.last_name,
        "full_name": contact.full_name,
        "phone": contact.phone,
        "email": contact.email,
        "company": contact.company,
        "source": contact.source,
        "category": contact.category,
        "status": contact.status,
        "owner": str(contact.owner.public_id) if contact.owner_id else None,
        "custom_fields": contact.custom_fields,
        "tags": [{"id": tag.pk, "name": tag.name, "color": tag.color} for tag in contact.tags.all()],
        "created_at": contact.created_at,
        "updated_at": contact.updated_at,
    }


def _resolve_contact(request, public_id):
    try:
        parsed_id = uuid.UUID(str(public_id))
    except (ValueError, TypeError) as exc:
        raise ValidationError({"contact": ["Identificador de contacto invalido."]}) from exc
    return get_object_or_404(_contact_queryset(request), public_id=parsed_id)


def _resolve_tags(request, raw_tags):
    if not isinstance(raw_tags, list):
        raise ValidationError({"tags": ["tags tem de ser uma lista de identificadores."]})
    try:
        tag_ids = {int(value) for value in raw_tags}
    except (TypeError, ValueError) as exc:
        raise ValidationError({"tags": ["Foi indicado um identificador de etiqueta invalido."]}) from exc
    tags = list(ContactTag.objects.filter(tenant=request.tenant, pk__in=tag_ids))
    if len(tags) != len(tag_ids):
        raise ValidationError({"tags": ["Uma etiqueta nao pertence a esta organizacao."]})
    return tags


def _resolve_user(request, raw_user):
    if raw_user in (None, ""):
        return None
    text = str(raw_user).strip()
    members = Membership.objects.filter(
        organization=request.organization,
        status=Membership.Status.ACTIVE,
    ).values_list("user_id", flat=True)
    queryset = User.objects.filter(pk__in=members)
    if text.isdigit():
        user = queryset.filter(pk=int(text)).first()
    else:
        user = queryset.filter(public_id=text).first()
    if user is None:
        raise ValidationError({"owner": ["O responsavel tem de ser membro activo da organizacao."]})
    return user


class ContactListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "contacts.create" if self.request.method == "POST" else "contacts.view"
        return super().get_permissions()

    def get(self, request):
        queryset = _contact_queryset(request).order_by("first_name", "last_name", "id")
        query = (request.query_params.get("q") or "").strip()
        if query:
            queryset = queryset.filter(
                Q(first_name__icontains=query)
                | Q(last_name__icontains=query)
                | Q(phone__icontains=query)
                | Q(email__icontains=query)
                | Q(company__icontains=query)
            )
        if request.query_params.get("status"):
            queryset = queryset.filter(status=request.query_params["status"])
        if request.query_params.get("tag"):
            queryset = queryset.filter(tags__pk=request.query_params["tag"])
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([_contact_data(contact) for contact in page])

    def post(self, request):
        data = request.data
        fields = {
            key: data[key]
            for key in ("first_name", "last_name", "phone", "email", "company", "source", "category", "status")
            if key in data
        }
        if "owner" in data:
            fields["owner"] = _resolve_user(request, data.get("owner"))
        try:
            tags = _resolve_tags(request, data.get("tags", []))
            contact = services.create_contact(
                tenant=request.tenant,
                actor=request.user,
                tags=tags,
                custom_fields=data.get("custom_fields") or {},
                **fields,
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError, ValidationError) as exc:
            return _error(exc)
        return Response(_contact_data(contact), status=201)


class ContactDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = {
            "GET": "contacts.view",
            "PATCH": "contacts.update",
            "DELETE": "contacts.delete",
        }.get(self.request.method, "contacts.view")
        return super().get_permissions()

    def get(self, request, public_id):
        return Response(_contact_data(_resolve_contact(request, public_id)))

    def patch(self, request, public_id):
        contact = _resolve_contact(request, public_id)
        fields = {
            key: request.data[key]
            for key in ("first_name", "last_name", "phone", "email", "company", "source", "category", "status")
            if key in request.data
        }
        if "owner" in request.data:
            fields["owner"] = _resolve_user(request, request.data.get("owner"))
        try:
            tags = _resolve_tags(request, request.data["tags"]) if "tags" in request.data else None
            contact = services.update_contact(
                tenant=request.tenant,
                contact=contact,
                actor=request.user,
                tags=tags,
                custom_fields=request.data.get("custom_fields") if "custom_fields" in request.data else None,
                **fields,
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError, ValidationError) as exc:
            return _error(exc)
        return Response(_contact_data(contact))

    def delete(self, request, public_id):
        contact = _resolve_contact(request, public_id)
        try:
            services.delete_contact(tenant=request.tenant, contact=contact)
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _error(exc)
        return Response(status=204)


class ContactTagsAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "contacts.update"

    def post(self, request, public_id):
        contact = _resolve_contact(request, public_id)
        try:
            tags = _resolve_tags(request, request.data.get("tags", []))
            contact = services.update_contact(
                tenant=request.tenant,
                contact=contact,
                actor=request.user,
                tags=tags,
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError, ValidationError) as exc:
            return _error(exc)
        return Response({"contact": str(contact.public_id), "tags": [{"id": tag.pk, "name": tag.name} for tag in contact.tags.all()]})


class ContactTimelineAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "contacts.view"

    def get(self, request, public_id):
        contact = _resolve_contact(request, public_id)
        queryset = Activity.objects.filter(tenant=request.tenant, contact=contact).select_related("actor").order_by("-occurred_at")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([
            {"id": item.pk, "type": item.type, "description": item.description, "actor": getattr(item.actor, "full_name", None), "metadata": item.metadata, "occurred_at": item.occurred_at}
            for item in page
        ])


class LeadListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "leads.manage" if self.request.method == "POST" else "leads.view"
        return super().get_permissions()

    def get(self, request):
        queryset = _lead_queryset(request).order_by("-created_at")
        if request.query_params.get("status"):
            queryset = queryset.filter(status=request.query_params["status"])
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([_lead_data(lead) for lead in page])

    def post(self, request):
        data = request.data
        fields = {
            key: data[key]
            for key in ("title", "origin", "interest_level", "priority", "status", "estimated_value", "lost_reason")
            if key in data
        }
        if data.get("contact"):
            fields["contact"] = _resolve_contact(request, data["contact"])
        if "owner" in data:
            fields["owner"] = _resolve_user(request, data.get("owner"))
        try:
            lead = services.create_lead(tenant=request.tenant, actor=request.user, **fields)
        except (DjangoValidationError, DjangoPermissionDenied, TenantError, ValidationError) as exc:
            return _error(exc)
        return Response(_lead_data(lead), status=201)


def _lead_data(lead):
    return {
        "public_id": str(lead.public_id),
        "title": lead.title,
        "contact": str(lead.contact.public_id) if lead.contact_id else None,
        "origin": lead.origin,
        "interest_level": lead.interest_level,
        "priority": lead.priority,
        "status": lead.status,
        "owner": str(lead.owner.public_id) if lead.owner_id else None,
        "estimated_value": str(lead.estimated_value) if lead.estimated_value is not None else None,
        "lost_reason": lead.lost_reason,
        "created_at": lead.created_at,
        "updated_at": lead.updated_at,
    }


class LeadDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "leads.manage" if self.request.method == "PATCH" else "leads.view"
        return super().get_permissions()

    def get(self, request, public_id):
        lead = get_object_or_404(_lead_queryset(request), public_id=public_id)
        return Response(_lead_data(lead))

    def patch(self, request, public_id):
        lead = get_object_or_404(_lead_queryset(request), public_id=public_id)
        data = request.data
        fields = {
            key: data[key]
            for key in ("title", "origin", "interest_level", "priority", "status", "estimated_value", "lost_reason")
            if key in data
        }
        if "contact" in data:
            fields["contact"] = _resolve_contact(request, data.get("contact")) if data.get("contact") else None
        if "owner" in data:
            fields["owner"] = _resolve_user(request, data.get("owner"))
        try:
            lead = services.update_lead(tenant=request.tenant, lead=lead, actor=request.user, **fields)
        except (DjangoValidationError, DjangoPermissionDenied, TenantError, ValidationError) as exc:
            return _error(exc)
        return Response(_lead_data(lead))


class TaskListCreateAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "tasks.manage" if self.request.method == "POST" else "tasks.view"
        return super().get_permissions()

    def get(self, request):
        queryset = _task_queryset(request).order_by("status", "due_at", "-created_at")
        if request.query_params.get("status"):
            queryset = queryset.filter(status=request.query_params["status"])
        if request.query_params.get("mine") in {"1", "true", "yes"}:
            queryset = queryset.filter(assignee=request.user)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([_task_data(task) for task in page])

    def post(self, request):
        data = request.data
        fields = {
            key: data[key]
            for key in ("title", "description", "status", "priority")
            if key in data
        }
        if data.get("contact"):
            fields["contact"] = _resolve_contact(request, data.get("contact"))
        if data.get("assignee"):
            fields["assignee"] = _resolve_user(request, data.get("assignee"))
        if "due_at" in data:
            fields["due_at"] = _parse_datetime(data.get("due_at"), "due_at")
        try:
            task = services.create_task(tenant=request.tenant, actor=request.user, **fields)
        except (DjangoValidationError, DjangoPermissionDenied, TenantError, ValidationError) as exc:
            return _error(exc)
        return Response(_task_data(task), status=201)


def _task_data(task):
    return {
        "public_id": str(task.public_id),
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "priority": task.priority,
        "assignee": str(task.assignee.public_id) if task.assignee_id else None,
        "contact": str(task.contact.public_id) if task.contact_id else None,
        "due_at": task.due_at,
        "completed_at": task.completed_at,
        "is_overdue": task.is_overdue,
    }


class TaskDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "tasks.manage" if self.request.method == "PATCH" else "tasks.view"
        return super().get_permissions()

    def get(self, request, public_id):
        task = get_object_or_404(_task_queryset(request), public_id=public_id)
        return Response(_task_data(task))

    def patch(self, request, public_id):
        task = get_object_or_404(_task_queryset(request), public_id=public_id)
        data = request.data
        fields = {key: data[key] for key in ("title", "description", "status", "priority") if key in data}
        if "contact" in data:
            fields["contact"] = _resolve_contact(request, data.get("contact")) if data.get("contact") else None
        if "assignee" in data:
            fields["assignee"] = _resolve_user(request, data.get("assignee"))
        if "due_at" in data:
            fields["due_at"] = _parse_datetime(data.get("due_at"), "due_at")
        try:
            task = services.update_task(tenant=request.tenant, task=task, actor=request.user, **fields)
        except (DjangoValidationError, DjangoPermissionDenied, TenantError, ValidationError) as exc:
            return _error(exc)
        return Response(_task_data(task))
