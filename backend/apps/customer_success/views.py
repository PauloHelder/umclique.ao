"""Interface interna para contratos, onboarding, tarefas e suporte."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.platform_admin.services import require_customer_success_staff

from . import services
from .forms import ContractForm, InternalTaskForm, ProjectForm, ServiceOfferingForm, TicketForm
from .models import (
    ImplementationProject,
    InternalTask,
    ServiceContract,
    ServiceOffering,
    SupportTicket,
)


class CustomerSuccessStaffMixin(LoginRequiredMixin):
    page_label = "Customer Success"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        require_customer_success_staff(request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("back_url", reverse("customer_success:dashboard"))
        context.setdefault("back_label", "Voltar a Customer Success")
        context.setdefault("hide_back", self.page_label == "Customer Success")
        context.setdefault(
            "breadcrumbs",
            [
                {"label": "Customer Success", "url": reverse("customer_success:dashboard")},
                {"label": self.page_label},
            ],
        )
        return context


class CustomerSuccessDashboardView(CustomerSuccessStaffMixin, TemplateView):
    page_label = "Customer Success"
    template_name = "customer_success/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            breadcrumbs=[{"label": "Customer Success"}],
            hide_back=True,
            offerings=ServiceOffering.objects.all(),
            contracts=ServiceContract.objects.select_related("client_organization", "service_offering")[:100],
            projects=ImplementationProject.objects.select_related("contract", "contract__client_organization")[:100],
            tickets=SupportTicket.objects.select_related("client_organization", "contract").prefetch_related("activities__actor")[:100],
            tasks=InternalTask.objects.select_related("contract", "project")[:100],
            project_status_choices=ImplementationProject.Status.choices,
            ticket_status_choices=SupportTicket.Status.choices,
            task_status_choices=InternalTask.Status.choices,
        )
        return context


class _CsFormView(CustomerSuccessStaffMixin, FormView):
    form_class = None
    page_label = "Novo registo"
    template_name = "customer_success/form.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["back_url"] = reverse("customer_success:dashboard")
        context["back_label"] = "Voltar a Customer Success"
        context["breadcrumbs"] = [
            {"label": "Customer Success", "url": reverse("customer_success:dashboard")},
            {"label": self.page_label},
        ]
        return context

    def invalid_service(self, exc, form):
        if isinstance(exc, PermissionDenied):
            raise exc
        if not isinstance(exc, ValidationError):
            raise exc
        for error in getattr(exc, "messages", [str(exc)]):
            form.add_error(None, error)
        return self.form_invalid(form)


class ServiceOfferingCreateView(_CsFormView):
    form_class = ServiceOfferingForm
    page_label = "Novo serviço"

    def form_valid(self, form):
        try:
            services.create_service_offering(
                actor=self.request.user,
                name=form.cleaned_data["name"],
                service_type=form.cleaned_data["service_type"],
                description=form.cleaned_data["description"],
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.invalid_service(exc, form)
        messages.success(self.request, "Serviço criado.")
        return redirect("customer_success:dashboard")


class ContractCreateView(_CsFormView):
    form_class = ContractForm
    page_label = "Novo contrato"

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            services.create_contract(
                actor=self.request.user,
                organization=data["client_organization"],
                contract_number=data["contract_number"],
                service_type=data["service_type"],
                status=data["status"],
                service_offering=data.get("service_offering"),
                start_date=data.get("start_date"),
                end_date=data.get("end_date"),
                value_monthly=data.get("value_monthly") or 0,
                value_once=data.get("value_once") or 0,
                sla_json=data["sla_json"],
                notes=data["notes"],
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.invalid_service(exc, form)
        messages.success(self.request, "Contrato criado.")
        return redirect("customer_success:dashboard")


class ProjectCreateView(_CsFormView):
    form_class = ProjectForm
    page_label = "Novo projecto"

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            services.create_project(
                actor=self.request.user,
                contract=data["contract"],
                name=data["name"],
                status=data["status"],
                checklist=data["checklist_json"],
                start_date=data.get("start_date"),
                due_date=data.get("due_date"),
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.invalid_service(exc, form)
        messages.success(self.request, "Projecto de onboarding criado.")
        return redirect("customer_success:dashboard")


class TicketCreateView(_CsFormView):
    form_class = TicketForm
    page_label = "Novo ticket"

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            services.create_ticket(
                actor=self.request.user,
                organization=data["client_organization"],
                subject=data["subject"],
                description=data["description"],
                priority=data["priority"],
                contract=data.get("contract"),
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.invalid_service(exc, form)
        messages.success(self.request, "Ticket de suporte criado.")
        return redirect("customer_success:dashboard")


class InternalTaskCreateView(_CsFormView):
    form_class = InternalTaskForm
    page_label = "Nova tarefa interna"

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            services.create_internal_task(
                actor=self.request.user,
                title=data["title"],
                description=data["description"],
                contract=data.get("contract"),
                project=data.get("project"),
                priority=data["priority"],
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.invalid_service(exc, form)
        messages.success(self.request, "Tarefa interna criada.")
        return redirect("customer_success:dashboard")


class TicketActivityCreateView(CustomerSuccessStaffMixin, View):
    http_method_names = ["post"]

    def post(self, request, public_id):
        ticket = get_object_or_404(SupportTicket, public_id=public_id)
        try:
            services.add_ticket_activity(
                actor=request.user,
                ticket=ticket,
                body=request.POST.get("body", ""),
                is_internal=request.POST.get("is_internal") == "1",
            )
        except ValidationError as exc:
            for error in getattr(exc, "messages", [str(exc)]):
                messages.error(request, error)
        else:
            messages.success(request, "Intervenção registada.")
        return redirect("customer_success:dashboard")


class ProjectStatusView(CustomerSuccessStaffMixin, View):
    http_method_names = ["post"]

    def post(self, request, public_id):
        project = get_object_or_404(ImplementationProject, public_id=public_id)
        try:
            services.update_project_status(actor=request.user, project=project, status=request.POST.get("status"))
        except ValidationError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Estado do projecto actualizado.")
        return redirect("customer_success:dashboard")


class TicketStatusView(CustomerSuccessStaffMixin, View):
    http_method_names = ["post"]

    def post(self, request, public_id):
        ticket = get_object_or_404(SupportTicket, public_id=public_id)
        try:
            services.update_ticket_status(actor=request.user, ticket=ticket, status=request.POST.get("status"))
        except ValidationError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Estado do ticket actualizado.")
        return redirect("customer_success:dashboard")


class InternalTaskStatusView(CustomerSuccessStaffMixin, View):
    http_method_names = ["post"]

    def post(self, request, public_id):
        task = get_object_or_404(InternalTask, public_id=public_id)
        try:
            services.update_internal_task_status(actor=request.user, task=task, status=request.POST.get("status"))
        except ValidationError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Estado da tarefa actualizado.")
        return redirect("customer_success:dashboard")
