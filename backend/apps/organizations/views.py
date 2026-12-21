"""Organizações — interface web: autocadastro, dados da organização e equipa."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import TemplateView
from django.views.generic.edit import CreateView, UpdateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.models import Membership
from apps.organizations.permissions import SYSTEM_ROLES, has_permission
from apps.organizations.services import (
    activate_organization,
    create_organization,
    update_organization,
)

from . import services
from .forms import MemberInviteForm, OrganizationForm


class OrganizationCreateView(LoginRequiredMixin, CreateView):
    """Autocadastro empresarial (PRD Módulo 01): cria tenant, organização e torna o
    utilizador em Owner."""

    template_name = "organizations/form.html"
    form_class = OrganizationForm
    success_url = reverse_lazy("core:home")

    def form_valid(self, form):
        self.object = create_organization(user=self.request.user, **form.cleaned_data)
        activate_organization(self.request, self.object.pk)
        return HttpResponseRedirect(str(self.get_success_url()))


class OrganizationSettingsView(TenantPermissionRequiredMixin, UpdateView):
    """Dados da organização activa. Ver exige `tenant.view`; gravar exige `tenant.update`."""

    template_name = "organizations/settings.html"
    form_class = OrganizationForm
    permission_key = "tenant.view"
    success_url = reverse_lazy("organizations:settings")

    def get_object(self, queryset=None):
        return self.request.organization

    def post(self, request, *args, **kwargs):
        if not has_permission(request.user, "tenant.update", request.membership):
            raise PermissionDenied
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        update_organization(
            tenant=self.request.tenant, organization=self.object, **form.cleaned_data
        )
        messages.success(self.request, "Dados da organização guardados.")
        return redirect(self.success_url)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_update"] = has_permission(
            self.request.user, "tenant.update", self.request.membership
        )
        return context


# --- Equipa: membros, convites e papéis (PRD Módulo 02) ---


def _service_error(request, exc) -> None:
    messages.error(request, " ".join(str(m) for m in getattr(exc, "messages", [str(exc)])))


class TeamView(TenantPermissionRequiredMixin, TemplateView):
    """Equipa da organização: membros activos, convites pendentes e papéis."""

    template_name = "organizations/team.html"
    permission_key = "members.view"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        membership = self.request.membership
        context.update(
            back_url="/",
            back_label="Voltar ao dashboard",
            breadcrumbs=[{"label": "Dashboard", "url": "/"}, {"label": "Equipa"}],
            members=(
                Membership.objects.filter(organization=self.request.organization)
                .select_related("user", "role", "invited_by")
                .order_by("user__full_name", "user__email")
            ),
            invite_form=MemberInviteForm(),
            role_choices=list(SYSTEM_ROLES.items()),
            can_invite=has_permission(user, "members.invite", membership),
            can_update=has_permission(user, "members.update", membership),
            can_remove=has_permission(user, "members.remove", membership),
        )
        return context


class MemberInviteView(TenantPermissionRequiredMixin, View):
    """Convida um utilizador (cria a conta se não existir) — «Convites de utilizadores»."""

    http_method_names = ["post"]
    permission_key = "members.invite"

    def post(self, request, *args, **kwargs):
        form = MemberInviteForm(request.POST)
        if not form.is_valid():
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)
            return redirect("organizations:team")
        try:
            result = services.invite_member(
                tenant=request.tenant,
                organization=request.organization,
                actor=request.user,
                email=form.cleaned_data["email"],
                full_name=form.cleaned_data.get("full_name", ""),
                role_key=form.cleaned_data["role"],
                request=request,
            )
        except ValidationError as exc:
            _service_error(request, exc)
            return redirect("organizations:team")
        if result["email_sent"]:
            messages.success(request, f"Convite enviado para {result['user'].email}.")
        else:
            messages.warning(
                request,
                "Convite criado, mas o email não pôde ser enviado. "
                f"Envia esta ligação ao utilizador: {result['link']}",
            )
        return redirect("organizations:team")


class MemberRoleView(TenantPermissionRequiredMixin, View):
    """Altera o papel de um membro — «Gestão de papéis»."""

    http_method_names = ["post"]
    permission_key = "members.update"

    def post(self, request, public_id, *args, **kwargs):
        membership = get_object_or_404(
            Membership.objects.filter(organization=request.organization),
            public_id=public_id,
        )
        try:
            services.change_member_role(
                tenant=request.tenant,
                membership=membership,
                role_key=request.POST.get("role", ""),
                actor=request.user,
            )
        except ValidationError as exc:
            _service_error(request, exc)
        else:
            messages.success(request, "Papel actualizado.")
        return redirect("organizations:team")


class MemberRemoveView(TenantPermissionRequiredMixin, View):
    """Remove um membro da organização — «Gestão de utilizadores»."""

    http_method_names = ["post"]
    permission_key = "members.remove"

    def post(self, request, public_id, *args, **kwargs):
        membership = get_object_or_404(
            Membership.objects.filter(organization=request.organization),
            public_id=public_id,
        )
        try:
            services.remove_member(
                tenant=request.tenant, membership=membership, actor=request.user
            )
        except ValidationError as exc:
            _service_error(request, exc)
        else:
            messages.success(request, "Membro removido da organização.")
        return redirect("organizations:team")


class MemberResendInviteView(TenantPermissionRequiredMixin, View):
    """Reenvia o convite de uma membership pendente."""

    http_method_names = ["post"]
    permission_key = "members.invite"

    def post(self, request, public_id, *args, **kwargs):
        membership = get_object_or_404(
            Membership.objects.filter(
                organization=request.organization,
                status=Membership.Status.INVITED,
            ),
            public_id=public_id,
        )
        try:
            result = services.resend_invite(
                tenant=request.tenant,
                membership=membership,
                actor=request.user,
                request=request,
            )
        except ValidationError as exc:
            _service_error(request, exc)
            return redirect("organizations:team")
        if result["email_sent"]:
            messages.success(request, f"Convite reenviado para {membership.user.email}.")
        else:
            messages.warning(
                request,
                "O email não pôde ser enviado. "
                f"Ligação do convite: {result['link']}",
            )
        return redirect("organizations:team")
