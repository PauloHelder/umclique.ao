from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import services
from .forms import AIAgentForm, KnowledgeBaseForm, KnowledgeDocumentForm
from .models import AIAgent, KnowledgeBase, KnowledgeDocument
from .tasks import process_document as process_document_task


def _can(request, key):
    return has_permission(request.user, key, request.membership)


def _navigation_context(page_label, *, kb=None):
    breadcrumbs = [{"label": "Conhecimento & IA", "url": reverse("knowledge:home")}]
    if kb is not None:
        breadcrumbs.append({"label": kb.name})
    breadcrumbs.append({"label": page_label})
    return {
        "back_url": reverse("knowledge:home"),
        "back_label": "Voltar a Conhecimento & IA",
        "breadcrumbs": breadcrumbs,
    }


class KnowledgeHomeView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "knowledge.view"
    template_name = "knowledge/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        tenant = self.request.tenant
        context.update({
            **_navigation_context("Conhecimento & IA"),
            "breadcrumbs": [
                {"label": "Dashboard", "url": reverse("core:home")},
                {"label": "Conhecimento & IA"},
            ],
            "back_url": reverse("core:home"),
            "back_label": "Voltar ao dashboard",
            "knowledge_bases": list(
                KnowledgeBase.objects.filter(tenant=tenant)
                .prefetch_related("documents")
                .order_by("name")
            ),
            "agents": list(AIAgent.objects.filter(tenant=tenant).prefetch_related("knowledge_bases").order_by("name")),
            "can_manage_knowledge": _can(self.request, "knowledge.manage"),
            "can_manage_agents": _can(self.request, "ai_agents.manage"),
            **_navigation_context("Conhecimento & IA"),
        })
        return context


class KnowledgeBaseCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "knowledge.manage"

    def get(self, request):
        return render(request, "knowledge/kb_form.html", {"form": KnowledgeBaseForm(), **_navigation_context("Nova base")})

    def post(self, request):
        form = KnowledgeBaseForm(request.POST)
        if not form.is_valid():
            return render(request, "knowledge/kb_form.html", {"form": form, **_navigation_context("Nova base")})
        try:
            services.create_knowledge_base(tenant=request.tenant, actor=request.user, membership=request.membership, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
            return render(request, "knowledge/kb_form.html", {"form": form, **_navigation_context("Nova base")})
        messages.success(request, "Base de conhecimento criada.")
        return redirect("knowledge:home")


class KnowledgeDocumentCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "knowledge.manage"

    def get(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        return render(request, "knowledge/document_form.html", {"form": KnowledgeDocumentForm(), "kb": kb, **_navigation_context("Novo documento", kb=kb)})

    def post(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        form = KnowledgeDocumentForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, "knowledge/document_form.html", {"form": form, "kb": kb, **_navigation_context("Novo documento", kb=kb)})
        try:
            data = form.cleaned_data
            doc = services.create_document(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                knowledge_base=kb,
                title=data["title"],
                source_type=data["source_type"],
                content_text=data.get("content_text", ""),
                source_url=data.get("source_url", ""),
                uploaded_file=data.get("uploaded_file"),
            )
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
            return render(request, "knowledge/document_form.html", {"form": form, "kb": kb, **_navigation_context("Novo documento", kb=kb)})
        process_document_task.delay(tenant_id=request.tenant.pk, document_id=doc.pk)
        messages.success(request, "Documento carregado e enviado para processamento.")
        return redirect("knowledge:home")


class AIAgentCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "ai_agents.manage"

    def get(self, request):
        return render(request, "knowledge/agent_form.html", {"form": AIAgentForm(tenant=request.tenant), **_navigation_context("Novo agente")})

    def post(self, request):
        form = AIAgentForm(request.POST, tenant=request.tenant)
        if not form.is_valid():
            return render(request, "knowledge/agent_form.html", {"form": form, **_navigation_context("Novo agente")})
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
            return render(request, "knowledge/agent_form.html", {"form": form, **_navigation_context("Novo agente")})
        messages.success(request, "Agente de IA criado.")
        return redirect("knowledge:home")


class KnowledgeBaseToggleView(TenantPermissionRequiredMixin, View):
    permission_key = "knowledge.manage"
    http_method_names = ["post"]

    def post(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        try:
            services.update_knowledge_base(
                tenant=request.tenant,
                knowledge_base=kb,
                actor=request.user,
                membership=request.membership,
                is_active=not kb.is_active,
            )
        except ValidationError as exc:
            for error in exc.messages:
                messages.error(request, error)
        else:
            messages.success(request, "Estado da base actualizado.")
        return redirect("knowledge:home")


class KnowledgeDocumentProcessView(TenantPermissionRequiredMixin, View):
    permission_key = "knowledge.manage"
    http_method_names = ["post"]

    def post(self, request, doc_id):
        doc = get_object_or_404(KnowledgeDocument.objects.filter(tenant=request.tenant), pk=doc_id)
        process_document_task.delay(tenant_id=request.tenant.pk, document_id=doc.pk)
        messages.success(request, "Documento reenviado para processamento.")
        return redirect("knowledge:home")


class KnowledgeDocumentDeleteView(TenantPermissionRequiredMixin, View):
    permission_key = "knowledge.manage"
    http_method_names = ["post"]

    def post(self, request, doc_id):
        doc = get_object_or_404(KnowledgeDocument.objects.filter(tenant=request.tenant), pk=doc_id)
        try:
            services.delete_document(
                tenant=request.tenant,
                document=doc,
                actor=request.user,
                membership=request.membership,
            )
        except ValidationError as exc:
            for error in exc.messages:
                messages.error(request, error)
        else:
            messages.success(request, "Documento eliminado.")
        return redirect("knowledge:home")


class AIAgentToggleView(TenantPermissionRequiredMixin, View):
    permission_key = "ai_agents.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        agent = get_object_or_404(AIAgent.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            services.update_agent(
                tenant=request.tenant,
                agent=agent,
                actor=request.user,
                membership=request.membership,
                is_active=not agent.is_active,
            )
        except ValidationError as exc:
            for error in exc.messages:
                messages.error(request, error)
        else:
            messages.success(request, "Estado do agente actualizado.")
        return redirect("knowledge:home")
