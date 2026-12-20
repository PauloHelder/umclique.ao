"""API REST do Automation Engine (API_SPECIFICATION.md §4.4).

Contratos: `GET/POST /workflows/`, `PATCH /workflows/{id}/`,
`POST /workflows/{id}/toggle/`, `GET /workflows/{id}/executions/` e
`GET /executions/{id}/logs/`. Todas as rotas exigem token, organizacao activa
(`X-Organization-ID`) e a permissao correspondente em `PERMISSIONS_MATRIX.md`.
"""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api.pagination import StandardPagination
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from apps.organizations.permissions import has_permission

from . import services
from .models import Workflow, WorkflowExecution, WorkflowLog, WorkflowNode, WorkflowTrigger

# --- Serializers ------------------------------------------------------------


class WorkflowTriggerSerializer(serializers.ModelSerializer):
    event_type_display = serializers.CharField(source="get_event_type_display", read_only=True)

    class Meta:
        model = WorkflowTrigger
        fields = [
            "event_type",
            "event_type_display",
            "config",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class WorkflowNodeSerializer(serializers.ModelSerializer):
    node_type_display = serializers.CharField(source="get_node_type_display", read_only=True)

    class Meta:
        model = WorkflowNode
        fields = [
            "id",
            "node_type",
            "node_type_display",
            "name",
            "position",
            "config",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class WorkflowSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    triggers = WorkflowTriggerSerializer(many=True, read_only=True)
    nodes = WorkflowNodeSerializer(many=True, read_only=True)

    class Meta:
        model = Workflow
        fields = [
            "public_id",
            "name",
            "description",
            "status",
            "status_display",
            "version",
            "max_executions_per_day",
            "activated_at",
            "triggers",
            "nodes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class WorkflowSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Workflow
        fields = ["public_id", "name"]


class WorkflowExecutionSerializer(serializers.ModelSerializer):
    workflow = WorkflowSummarySerializer(read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = WorkflowExecution
        fields = [
            "public_id",
            "workflow",
            "trigger_event_type",
            "source_entity_type",
            "source_entity_id",
            "status",
            "status_display",
            "started_at",
            "finished_at",
            "attempt",
            "idempotency_key",
            "error_message",
            "token_usage",
            "result",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class WorkflowLogSerializer(serializers.ModelSerializer):
    level_display = serializers.CharField(source="get_level_display", read_only=True)
    node_name = serializers.CharField(source="node.name", read_only=True, default=None)

    class Meta:
        model = WorkflowLog
        fields = [
            "id",
            "execution",
            "node",
            "node_name",
            "level",
            "level_display",
            "message",
            "data",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


# --- Helpers ----------------------------------------------------------------


def _validation_error(message: str):
    raise ValidationError({"detail": [message]})


def _from_django_validation(exc: DjangoValidationError):
    raise ValidationError({"detail": list(exc.messages)}) from exc


def _require_permission(request, key: str) -> None:
    if not has_permission(request.user, key, request.membership):
        raise PermissionDenied("Nao tens permissao para esta accao de automacao.")


def _get_workflow(public_id) -> Workflow:
    return get_object_or_404(
        Workflow.objects.prefetch_related("triggers", "nodes"), public_id=public_id
    )


def _get_execution(public_id) -> WorkflowExecution:
    return get_object_or_404(
        WorkflowExecution.objects.select_related("workflow"), public_id=public_id
    )


def _parse_int(value, default=None):
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        _validation_error("O limite diario tem de ser numerico.")


def _parse_nodes(raw):
    if raw is None:
        return []
    if not isinstance(raw, list):
        _validation_error("`nodes` tem de ser uma lista.")
    return raw


# --- Endpoints --------------------------------------------------------------


class WorkflowCollectionAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "automation.manage" if self.request.method == "POST" else "automation.view"
        )
        return super().get_permissions()

    def get(self, request):
        queryset = Workflow.objects.prefetch_related("triggers", "nodes").order_by(
            "-updated_at", "-id"
        )
        status_filter = (request.query_params.get("status") or "").strip()
        if status_filter in Workflow.Status.values:
            queryset = queryset.filter(status=status_filter)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(WorkflowSerializer(page, many=True).data)

    def post(self, request):
        data = request.data
        name = data.get("name")
        trigger_event_type = data.get("trigger_event_type")
        if not isinstance(name, str):
            _validation_error("O campo `name` e obrigatorio.")
        if not isinstance(trigger_event_type, str):
            _validation_error("O campo `trigger_event_type` e obrigatorio.")
        trigger_config = data.get("trigger_config") or {}
        try:
            workflow = services.create_workflow(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=name,
                description=data.get("description") or "",
                trigger_event_type=trigger_event_type,
                trigger_config=trigger_config,
                max_executions_per_day=_parse_int(
                    data.get("max_executions_per_day"), default=1000
                ),
                nodes=_parse_nodes(data.get("nodes")),
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        workflow = _get_workflow(workflow.public_id)
        return Response(WorkflowSerializer(workflow).data, status=status.HTTP_201_CREATED)


class WorkflowDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "automation.manage" if self.request.method == "PATCH" else "automation.view"
        )
        return super().get_permissions()

    def get(self, request, public_id):
        workflow = _get_workflow(public_id)
        return Response(WorkflowSerializer(workflow).data)

    def patch(self, request, public_id):
        workflow = _get_workflow(public_id)
        data = request.data
        try:
            workflow = services.update_workflow(
                tenant=request.tenant,
                workflow=workflow,
                actor=request.user,
                membership=request.membership,
                name=data.get("name") if "name" in data else None,
                description=data.get("description") if "description" in data else None,
                max_executions_per_day=(
                    _parse_int(data.get("max_executions_per_day"))
                    if "max_executions_per_day" in data
                    else None
                ),
                trigger_event_type=(
                    data.get("trigger_event_type")
                    if "trigger_event_type" in data
                    else None
                ),
                trigger_config=(
                    data.get("trigger_config") if "trigger_config" in data else None
                ),
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        workflow = _get_workflow(workflow.public_id)
        return Response(WorkflowSerializer(workflow).data)


class WorkflowToggleAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission]
    permission_key = "automation.manage"

    def post(self, request, public_id):
        workflow = _get_workflow(public_id)
        _require_permission(request, self.permission_key)
        try:
            workflow = services.toggle_workflow(
                tenant=request.tenant,
                workflow=workflow,
                actor=request.user,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        workflow = _get_workflow(workflow.public_id)
        return Response(WorkflowSerializer(workflow).data)


class WorkflowExecutionsAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "automation.executions.view"

    def get(self, request, public_id):
        workflow = _get_workflow(public_id)
        queryset = WorkflowExecution.objects.filter(workflow=workflow).select_related(
            "workflow"
        )
        status_filter = (request.query_params.get("status") or "").strip()
        if status_filter in WorkflowExecution.Status.values:
            queryset = queryset.filter(status=status_filter)
        queryset = queryset.order_by("-created_at", "-id")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(
            WorkflowExecutionSerializer(page, many=True).data
        )


class ExecutionLogsAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "automation.executions.view"

    def get(self, request, public_id):
        execution = _get_execution(public_id)
        queryset = WorkflowLog.objects.filter(execution=execution).select_related(
            "node"
        ).order_by("created_at", "id")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(WorkflowLogSerializer(page, many=True).data)


class ExecutionReprocessAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission]
    permission_key = "automation.manage"

    def post(self, request, public_id):
        execution = _get_execution(public_id)
        _require_permission(request, self.permission_key)
        try:
            execution = services.reprocess_execution(
                tenant=request.tenant,
                execution=execution,
                actor=request.user,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        execution = _get_execution(execution.public_id)
        return Response(WorkflowExecutionSerializer(execution).data, status=status.HTTP_202_ACCEPTED)
