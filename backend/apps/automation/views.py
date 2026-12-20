"""Interface web do Automation Engine (PRD Modulo 07)."""

import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import DetailView, ListView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import services
from .forms import NodeForm, WorkflowForm
from .models import Workflow, WorkflowExecution

PAGE_SIZE = 25


def _can(request, key: str) -> bool:
    return has_permission(request.user, key, request.membership)


def _workflow_queryset():
    return (
        Workflow.objects.select_related("created_by")
        .prefetch_related("triggers", "nodes")
        .annotate(
            executions_count=Count("executions", distinct=True),
            failed_count=Count(
                "executions",
                filter=Q(
                    executions__status__in=[
                        WorkflowExecution.Status.FAILED,
                        WorkflowExecution.Status.PENDING,
                        WorkflowExecution.Status.RUNNING,
                    ]
                ),
                distinct=True,
            ),
        )
    )


class WorkflowListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "automation.view"
    template_name = "automation/workflow_list.html"
    context_object_name = "workflows"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        queryset = _workflow_queryset()
        status = (self.request.GET.get("status") or "").strip()
        if status in Workflow.Status.values:
            queryset = queryset.filter(status=status)
        return queryset.order_by("-updated_at", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        context.update(
            can_manage=_can(self.request, "automation.manage"),
            can_view_executions=_can(self.request, "automation.executions.view"),
            statuses=Workflow.Status.choices,
            filters={"status": (self.request.GET.get("status") or "").strip()},
            query_string=params.urlencode(),
        )
        return context


class WorkflowCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "automation.manage"

    def _render(self, request, form):
        return render(request, "automation/workflow_form.html", {"form": form, "is_edit": False})

    def get(self, request):
        return self._render(request, WorkflowForm())

    def post(self, request):
        form = WorkflowForm(request.POST)
        if not form.is_valid():
            return self._render(request, form)
        try:
            workflow = services.create_workflow(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=form.cleaned_data["name"],
                description=form.cleaned_data["description"],
                trigger_event_type=form.cleaned_data["trigger_event_type"],
                trigger_config=form.cleaned_data["trigger_config"],
                max_executions_per_day=form.cleaned_data["max_executions_per_day"],
            )
        except (ValidationError, PermissionDenied) as exc:
            form.add_error(None, "; ".join(getattr(exc, "messages", [str(exc)])))
            return self._render(request, form)
        messages.success(request, "Workflow criado em rascunho. Adiciona accoes e activa-o.")
        return redirect("automation:workflow_detail", public_id=workflow.public_id)


class WorkflowDetailView(TenantPermissionRequiredMixin, DetailView):
    permission_key = "automation.view"
    template_name = "automation/workflow_detail.html"
    context_object_name = "workflow"

    def get_object(self, queryset=None):
        return get_object_or_404(
            _workflow_queryset(), public_id=self.kwargs["public_id"]
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        workflow = self.object
        context.update(
            triggers=list(workflow.triggers.all()),
            nodes=list(workflow.nodes.all()),
            edges=list(workflow.edges.select_related("source_node", "target_node")),
            executions=list(
                workflow.executions.select_related("workflow").order_by("-created_at", "-id")[:10]
            ),
            node_form=NodeForm(),
            can_manage=_can(self.request, "automation.manage"),
            can_view_executions=_can(
                self.request, "automation.executions.view"
            ),
        )
        return context


class WorkflowUpdateView(TenantPermissionRequiredMixin, View):
    permission_key = "automation.manage"

    def _workflow(self, request):
        return get_object_or_404(Workflow.objects, public_id=self.kwargs["public_id"])

    def _render(self, request, workflow, form):
        return render(
            request,
            "automation/workflow_form.html",
            {"form": form, "is_edit": True, "workflow": workflow},
        )

    def get(self, request, public_id):
        workflow = self._workflow(request)
        return self._render(request, workflow, WorkflowForm(workflow=workflow))

    def post(self, request, public_id):
        workflow = self._workflow(request)
        form = WorkflowForm(request.POST, workflow=workflow)
        if not form.is_valid():
            return self._render(request, workflow, form)
        try:
            services.update_workflow(
                tenant=request.tenant,
                workflow=workflow,
                actor=request.user,
                membership=request.membership,
                name=form.cleaned_data["name"],
                description=form.cleaned_data["description"],
                trigger_event_type=form.cleaned_data["trigger_event_type"],
                trigger_config=form.cleaned_data["trigger_config"],
                max_executions_per_day=form.cleaned_data["max_executions_per_day"],
            )
        except (ValidationError, PermissionDenied) as exc:
            form.add_error(None, "; ".join(getattr(exc, "messages", [str(exc)])))
            return self._render(request, workflow, form)
        messages.success(request, "Workflow actualizado.")
        return redirect("automation:workflow_detail", public_id=workflow.public_id)


class WorkflowToggleView(TenantPermissionRequiredMixin, View):
    permission_key = "automation.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        workflow = get_object_or_404(Workflow.objects, public_id=public_id)
        try:
            updated = services.toggle_workflow(
                tenant=request.tenant,
                workflow=workflow,
                actor=request.user,
                membership=request.membership,
            )
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
        else:
            if updated.status == Workflow.Status.ACTIVE:
                messages.success(request, "Workflow activado.")
            else:
                messages.success(request, "Workflow pausado.")
        return redirect("automation:workflow_detail", public_id=public_id)


class WorkflowNodeCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "automation.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        workflow = get_object_or_404(Workflow.objects, public_id=public_id)
        form = NodeForm(request.POST)
        if form.is_valid():
            try:
                services.add_node(
                    tenant=request.tenant,
                    workflow=workflow,
                    actor=request.user,
                    membership=request.membership,
                    node_type=form.cleaned_data["node_type"],
                    name=form.cleaned_data["name"],
                    config=form.cleaned_data["config"],
                )
            except (ValidationError, PermissionDenied) as exc:
                messages.error(request, "; ".join(getattr(exc, "messages", [str(exc)])))
            else:
                messages.success(request, "No adicionado ao workflow.")
        else:
            errors = [
                f"{field}: {' '.join(messages_list)}"
                if field != "__all__"
                else " ".join(messages_list)
                for field, messages_list in form.errors.items()
            ]
            messages.error(request, "Configuracao invalida: " + " ".join(errors))
        return redirect("automation:workflow_detail", public_id=public_id)


class WorkflowNodeDeleteView(TenantPermissionRequiredMixin, View):
    permission_key = "automation.manage"
    http_method_names = ["post"]

    def post(self, request, public_id, pk):
        workflow = get_object_or_404(Workflow.objects, public_id=public_id)
        node = get_object_or_404(workflow.nodes, pk=pk)
        try:
            services.delete_node(
                tenant=request.tenant,
                workflow=workflow,
                node=node,
                actor=request.user,
                membership=request.membership,
            )
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, "; ".join(getattr(exc, "messages", [str(exc)])))
        else:
            messages.success(request, "No removido.")
        return redirect("automation:workflow_detail", public_id=public_id)


class ExecutionListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "automation.executions.view"
    template_name = "automation/execution_list.html"
    context_object_name = "executions"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        queryset = WorkflowExecution.objects.select_related("workflow", "workflow__created_by")
        workflow_public = (self.request.GET.get("workflow") or "").strip()
        if workflow_public:
            queryset = queryset.filter(workflow__public_id=workflow_public)
        status = (self.request.GET.get("status") or "").strip()
        if status in WorkflowExecution.Status.values:
            queryset = queryset.filter(status=status)
        return queryset.order_by("-created_at", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        context.update(
            workflows=Workflow.objects.order_by("name"),
            statuses=WorkflowExecution.Status.choices,
            filters={
                "workflow": (self.request.GET.get("workflow") or "").strip(),
                "status": (self.request.GET.get("status") or "").strip(),
            },
            query_string=params.urlencode(),
            can_manage=_can(self.request, "automation.manage"),
        )
        return context


class ExecutionDetailView(TenantPermissionRequiredMixin, DetailView):
    permission_key = "automation.executions.view"
    template_name = "automation/execution_detail.html"
    context_object_name = "execution"

    def get_object(self, queryset=None):
        return get_object_or_404(
            WorkflowExecution.objects.select_related("workflow"),
            public_id=self.kwargs["public_id"],
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        execution = self.object
        context.update(
            logs=list(execution.logs.select_related("node").order_by("created_at", "id")),
            result_json=json.dumps(execution.result or {}, indent=2, ensure_ascii=False, default=str),
            can_manage=_can(self.request, "automation.manage"),
        )
        return context


class ExecutionReprocessView(TenantPermissionRequiredMixin, View):
    permission_key = "automation.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        execution = get_object_or_404(WorkflowExecution.objects.select_related("workflow"), public_id=public_id)
        try:
            services.reprocess_execution(
                tenant=request.tenant,
                execution=execution,
                actor=request.user,
                membership=request.membership,
            )
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, "; ".join(getattr(exc, "messages", [str(exc)])))
        else:
            messages.success(request, "Reprocessamento agendado.")
        return redirect("automation:execution_detail", public_id=public_id)
