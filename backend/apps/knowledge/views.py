import time

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import providers, services
from .forms import (
    AIAgentForm,
    AIEmbeddingConfigurationForm,
    KnowledgeBaseForm,
    KnowledgeDocumentForm,
    PreviewForm,
)
from .models import AIAgent, AIEmbeddingConfiguration, KnowledgeBase, KnowledgeDocument
from .tasks import process_document as process_document_task
from .tools import TOOL_DEFINITIONS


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
            "embedding_configuration": AIEmbeddingConfiguration.objects.filter(
                tenant=tenant
            ).first(),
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
                chat_provider=data["chat_provider"],
                chat_model=data.get("chat_model", ""),
                chat_base_url=data.get("chat_base_url", ""),
                chat_api_key=data.get("chat_api_key", ""),
                channel=data.get("channel"),
                temperature=data["temperature"],
                max_tokens_per_day=data["max_tokens_per_day"],
                max_context_tokens=data["max_context_tokens"],
                input_cost_per_1k=data.get("input_cost_per_1k") or 0,
                output_cost_per_1k=data.get("output_cost_per_1k") or 0,
                knowledge_base_ids=list(data.get("knowledge_bases").values_list("id", flat=True)),
                is_active=data.get("is_active", True),
                auto_attendance=data.get("auto_attendance", True),
                allowed_actions=list(data.get("allowed_actions") or []),
                handoff_rules=data.get("handoff_rules") or {},
            )
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
            return render(request, "knowledge/agent_form.html", {"form": form, **_navigation_context("Novo agente")})
        messages.success(request, "Agente de IA criado.")
        return redirect("knowledge:home")


class AIAgentUpdateView(TenantPermissionRequiredMixin, View):
    permission_key = "ai_agents.manage"

    def _agent(self, request, public_id):
        return get_object_or_404(
            AIAgent.objects.filter(tenant=request.tenant), public_id=public_id
        )

    def get(self, request, public_id):
        agent = self._agent(request, public_id)
        form = AIAgentForm(tenant=request.tenant, agent=agent)
        return render(
            request,
            "knowledge/agent_form.html",
            {
                "form": form,
                "agent": agent,
                "is_edit": True,
                **_navigation_context("Editar agente"),
            },
        )

    def post(self, request, public_id):
        agent = self._agent(request, public_id)
        form = AIAgentForm(request.POST, tenant=request.tenant, agent=agent)
        if not form.is_valid():
            return render(
                request,
                "knowledge/agent_form.html",
                {
                    "form": form,
                    "agent": agent,
                    "is_edit": True,
                    **_navigation_context("Editar agente"),
                },
            )
        data = form.cleaned_data
        try:
            services.update_agent(
                tenant=request.tenant,
                agent=agent,
                actor=request.user,
                membership=request.membership,
                name=data["name"],
                description=data.get("description", ""),
                instructions=data.get("instructions", ""),
                personality=data.get("personality", ""),
                chat_provider=data["chat_provider"],
                chat_model=data.get("chat_model", ""),
                chat_base_url=data.get("chat_base_url", ""),
                chat_api_key=data.get("chat_api_key", ""),
                channel=data.get("channel"),
                temperature=data["temperature"],
                max_tokens_per_day=data["max_tokens_per_day"],
                max_context_tokens=data["max_context_tokens"],
                input_cost_per_1k=data.get("input_cost_per_1k") or 0,
                output_cost_per_1k=data.get("output_cost_per_1k") or 0,
                knowledge_base_ids=list(
                    data.get("knowledge_bases").values_list("id", flat=True)
                ),
                is_active=data.get("is_active", True),
                auto_attendance=data.get("auto_attendance", True),
                allowed_actions=list(data.get("allowed_actions") or []),
                handoff_rules=data.get("handoff_rules") or {},
            )
        except ValidationError as exc:
            form.add_error(None, "; ".join(exc.messages))
            return render(
                request,
                "knowledge/agent_form.html",
                {
                    "form": form,
                    "agent": agent,
                    "is_edit": True,
                    **_navigation_context("Editar agente"),
                },
            )
        messages.success(request, "Agente de IA actualizado.")
        return redirect("knowledge:home")


# --- Testes de ligação (provider de chat e embeddings) -----------------------


def _chat_provider_and_model(agent, model_config):
    if agent.chat_provider and agent.chat_provider != AIAgent.ChatProvider.LEGACY:
        return str(agent.chat_provider), str(agent.chat_model or "—")
    provider = str(getattr(model_config, "provider", "—")) if model_config else "—"
    model = str(getattr(model_config, "model", "—")) if model_config else "—"
    return provider, model


class AIAgentTestConnectionView(TenantPermissionRequiredMixin, View):
    """Um pedido real mínimo ao provider de chat do agente (não guarda nada)."""

    permission_key = "ai_agents.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        agent = get_object_or_404(
            AIAgent.objects.filter(tenant=request.tenant), public_id=public_id
        )
        model_config = agent.model_configuration or services.get_default_model_configuration()
        provider, model = _chat_provider_and_model(agent, model_config)
        started = time.monotonic()
        try:
            result = providers.generate_reply(
                model_configuration=model_config,
                agent=agent,
                query="Responde apenas com: OK",
                context_chunks=[],
            )
        except ValidationError as exc:
            error = " ".join(getattr(exc, "messages", None) or [str(exc)])
            messages.error(
                request,
                f"Teste de ligação falhou — {provider} · {model}: {error}",
            )
        else:
            latency_ms = int((time.monotonic() - started) * 1000)
            note = (
                " · modo simulado (sem chamada real)"
                if getattr(settings, "AI_PROVIDER_SIMULATE", False)
                else ""
            )
            answer = str(result.get("text") or "")[:60]
            messages.success(
                request,
                f"Ligação OK — {provider} · {model} · {latency_ms} ms{note}. "
                f"Resposta: {answer or '—'}",
            )
        return redirect("knowledge:agent_detail", public_id=agent.public_id)


class AIEmbeddingTestView(TenantPermissionRequiredMixin, View):
    """Teste real ao provider de embeddings guardado desta organização."""

    permission_key = "ai_agents.manage"
    http_method_names = ["post"]

    def post(self, request):
        tenant = request.tenant
        config = services._resolve_embedding_configuration(tenant)
        if config is None:
            messages.error(
                request,
                "Configura primeiro o provider de embeddings e clica em Guardar.",
            )
            return redirect("knowledge:embedding_config")
        provider = str(getattr(config, "provider", "—"))
        model = str(
            getattr(config, "model", "") or getattr(config, "embedding_model", "") or "—"
        )
        started = time.monotonic()
        try:
            if getattr(settings, "AI_PROVIDER_SIMULATE", False):
                vector = services.embed_text("teste de ligacao do umclique")
                note = " · modo simulado (sem chamada real)"
            else:
                vector = providers.generate_embedding(
                    model_configuration=config, text="teste de ligacao do umclique"
                )
                note = ""
        except ValidationError as exc:
            error = " ".join(getattr(exc, "messages", None) or [str(exc)])
            messages.error(
                request,
                f"Teste de embeddings falhou — {provider} · {model}: {error}",
            )
        else:
            latency_ms = int((time.monotonic() - started) * 1000)
            messages.success(
                request,
                f"Ligação OK — {provider} · {model} · {len(vector)} dimensões · "
                f"{latency_ms} ms{note}",
            )
        return redirect("knowledge:embedding_config")


class AIEmbeddingConfigurationView(TenantPermissionRequiredMixin, View):
    permission_key = "ai_agents.manage"

    def _render(self, request, form):
        return render(
            request,
            "knowledge/embedding_form.html",
            {
                "form": form,
                **_navigation_context("Embeddings"),
            },
        )

    def get(self, request):
        config = AIEmbeddingConfiguration.objects.filter(tenant=request.tenant).first()
        return self._render(
            request, AIEmbeddingConfigurationForm(configuration=config)
        )

    def post(self, request):
        config = AIEmbeddingConfiguration.objects.filter(tenant=request.tenant).first()
        form = AIEmbeddingConfigurationForm(request.POST, configuration=config)
        if not form.is_valid():
            return self._render(request, form)
        try:
            services.save_embedding_configuration(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                **form.cleaned_data,
            )
        except ValidationError as exc:
            form.add_error(None, "; ".join(exc.messages))
            return self._render(request, form)
        messages.success(
            request,
            "Configuração de embeddings guardada. Reprocessa os documentos existentes "
            "se alteraste o provider ou o modelo.",
        )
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


class AIAgentDetailView(TenantPermissionRequiredMixin, View):
    permission_key = "ai_agents.view"
    template_name = "knowledge/agent_detail.html"

    def _agent(self, request, public_id):
        return get_object_or_404(
            AIAgent.objects.filter(tenant=request.tenant).select_related(
                "channel", "model_configuration"
            ),
            public_id=public_id,
        )

    def _context(self, request, agent, *, form=None, preview=None):
        from .models import AIAgentExecution

        executions = list(
            AIAgentExecution.objects.filter(ai_agent=agent)
            .select_related("conversation", "handoff_to")
            .order_by("-created_at", "-id")[:25]
        )
        kbs = list(agent.knowledge_bases.all())
        kb_state = []
        for kb in kbs:
            docs = list(kb.documents.all())
            ready = sum(1 for doc in docs if doc.processing_status == "ready")
            chunks = sum(doc.chunk_count for doc in docs)
            kb_state.append(
                {
                    "kb": kb,
                    "documents": len(docs),
                    "ready": ready,
                    "chunks": chunks,
                    "indexed": bool(docs) and ready == len(docs),
                }
            )
        return {
            "agent": agent,
            "kb_state": kb_state,
            "executions": executions,
            "preview_form": form or PreviewForm(),
            "preview": preview,
            "can_manage_agents": _can(request, "ai_agents.manage"),
            "tool_definitions": TOOL_DEFINITIONS,
            "allowed_tools": list(agent.allowed_actions or []),
            **_navigation_context("Agente de IA"),
        }

    def get(self, request, public_id):
        agent = self._agent(request, public_id)
        return render(request, self.template_name, self._context(request, agent))

    def post(self, request, public_id):
        agent = self._agent(request, public_id)
        if not _can(request, "ai_agents.manage"):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
        form = PreviewForm(request.POST)
        preview = None
        if form.is_valid():
            try:
                preview = services.preview_agent(
                    tenant=request.tenant, agent=agent, query=form.cleaned_data["query"]
                )
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
        return render(
            request,
            self.template_name,
            self._context(request, agent, form=form, preview=preview),
        )
