from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import TemplateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import services
from .forms import AIAgentForm, KnowledgeBaseForm, KnowledgeDocumentForm
from .models import AIAgent, KnowledgeBase
from .tasks import process_document as process_document_task


def _can(request, key):
    return has_permission(request.user, key, request.membership)


class KnowledgeHomeView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "knowledge.view"
    template_name = "knowledge/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        tenant = self.request.tenant
        context.update({
            "knowledge_bases": list(KnowledgeBase.objects.filter(tenant=tenant).order_by("name")),
            "agents": list(AIAgent.objects.filter(tenant=tenant).prefetch_related("knowledge_bases").order_by("name")),
            "can_manage_knowledge": _can(self.request, "knowledge.manage"),
            "can_manage_agents": _can(self.request, "ai_agents.manage"),
        })
        return context


class KnowledgeBaseCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "knowledge.manage"

    def get(self, request):
        return render(request, "knowledge/kb_form.html", {"form": KnowledgeBaseForm()})

    def post(self, request):
        form = KnowledgeBaseForm(request.POST)
        if not form.is_valid():
            return render(request, "knowledge/kb_form.html", {"form": form})
        try:
            services.create_knowledge_base(tenant=request.tenant, actor=request.user, membership=request.membership, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
            return render(request, "knowledge/kb_form.html", {"form": form})
        messages.success(request, "Base de conhecimento criada.")
        return redirect("knowledge:home")


class KnowledgeDocumentCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "knowledge.manage"

    def get(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        return render(request, "knowledge/document_form.html", {"form": KnowledgeDocumentForm(), "kb": kb})

    def post(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        form = KnowledgeDocumentForm(request.POST)
        if not form.is_valid():
            return render(request, "knowledge/document_form.html", {"form": form, "kb": kb})
        try:
            doc = services.create_document(tenant=request.tenant, actor=request.user, membership=request.membership, knowledge_base=kb, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
            return render(request, "knowledge/document_form.html", {"form": form, "kb": kb})
        process_document_task.delay(tenant_id=request.tenant.pk, document_id=doc.pk)
        messages.success(request, "Documento carregado e enviado para processamento.")
        return redirect("knowledge:home")


class AIAgentCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "ai_agents.manage"

    def get(self, request):
        return render(request, "knowledge/agent_form.html", {"form": AIAgentForm(tenant=request.tenant)})

    def post(self, request):
        form = AIAgentForm(request.POST, tenant=request.tenant)
        if not form.is_valid():
            return render(request, "knowledge/agent_form.html", {"form": form})
        data = form.cleaned_data
        try:
            services.create_agent(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=data["name"],
                instructions=data.get("instructions", ""),
                personality=data.get("personality", ""),
                knowledge_base_ids=list(data.get("knowledge_bases").values_list("id", flat=True)),
                is_active=data.get("is_active", True),
            )
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
            return render(request, "knowledge/agent_form.html", {"form": form})
        messages.success(request, "Agente de IA criado.")
        return redirect("knowledge:home")
