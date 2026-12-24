from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api.pagination import StandardPagination
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from apps.whatsapp.models import Channel

from . import services
from .models import (
    AIAgent,
    AIAgentExecution,
    KnowledgeBase,
    KnowledgeDocument,
)
from .tasks import process_document as process_document_task


def _err(exc: DjangoValidationError):
    return Response({"error": {"code": "validation_error", "message": list(exc.messages), "details": {}}}, status=status.HTTP_400_BAD_REQUEST)


class KnowledgeBaseListAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "knowledge.manage" if self.request.method == "POST" else "knowledge.view"
        return super().get_permissions()

    def get(self, request):
        qs = KnowledgeBase.objects.filter(tenant=request.tenant).order_by("name", "id")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([
            {"id": kb.id, "name": kb.name, "description": kb.description, "is_active": kb.is_active}
            for kb in page
        ])

    def post(self, request):
        try:
            kb = services.create_knowledge_base(tenant=request.tenant, actor=request.user, membership=request.membership, name=request.data.get("name"), description=request.data.get("description", ""), is_active=request.data.get("is_active", True))
        except DjangoValidationError as exc:
            return _err(exc)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        return Response({"id": kb.id, "name": kb.name, "description": kb.description, "is_active": kb.is_active}, status=201)


class KnowledgeBaseDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "knowledge.view" if self.request.method == "GET" else "knowledge.manage"
        return super().get_permissions()

    def get(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        return Response({"id": kb.pk, "name": kb.name, "description": kb.description, "is_active": kb.is_active})

    def patch(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        try:
            kb = services.update_knowledge_base(
                tenant=request.tenant,
                knowledge_base=kb,
                actor=request.user,
                membership=request.membership,
                name=request.data.get("name", services._UNSET),
                description=request.data.get("description", services._UNSET),
                is_active=request.data.get("is_active", services._UNSET),
            )
        except DjangoValidationError as exc:
            return _err(exc)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        return Response({"id": kb.pk, "name": kb.name, "description": kb.description, "is_active": kb.is_active})

    def delete(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        try:
            services.delete_knowledge_base(tenant=request.tenant, knowledge_base=kb, actor=request.user, membership=request.membership)
        except DjangoValidationError as exc:
            return _err(exc)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        return Response(status=204)


class KnowledgeDocumentListAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "knowledge.manage" if self.request.method == "POST" else "knowledge.view"
        return super().get_permissions()

    def get(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        qs = KnowledgeDocument.objects.filter(tenant=request.tenant, knowledge_base=kb).order_by("-created_at", "-id")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([
            {"id": d.id, "title": d.title, "source_type": d.source_type, "original_filename": d.original_filename, "size_bytes": d.size_bytes, "processing_status": d.processing_status, "chunk_count": d.chunk_count, "error_message": d.error_message}
            for d in page
        ])

    def post(self, request, kb_id):
        kb = get_object_or_404(KnowledgeBase.objects.filter(tenant=request.tenant), pk=kb_id)
        try:
            doc = services.create_document(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                knowledge_base=kb,
                title=request.data.get("title"),
                source_type=request.data.get("source_type", "text"),
                content_text=request.data.get("content_text", ""),
                source_url=request.data.get("source_url", ""),
                file_url=request.data.get("file_url", ""),
                uploaded_file=request.FILES.get("file"),
            )
        except DjangoValidationError as exc:
            return _err(exc)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        process_document_task.delay(tenant_id=request.tenant.pk, document_id=doc.pk)
        return Response({"id": doc.id, "title": doc.title, "processing_status": doc.processing_status}, status=201)


class KnowledgeDocumentDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "knowledge.manage"

    def delete(self, request, doc_id):
        doc = get_object_or_404(KnowledgeDocument.objects.filter(tenant=request.tenant), pk=doc_id)
        try:
            services.delete_document(tenant=request.tenant, document=doc, actor=request.user, membership=request.membership)
        except DjangoValidationError as exc:
            return _err(exc)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        return Response(status=204)


class KnowledgeDocumentProcessAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "knowledge.manage"

    def post(self, request, doc_id):
        doc = get_object_or_404(KnowledgeDocument.objects.filter(tenant=request.tenant), pk=doc_id)
        process_document_task.delay(tenant_id=request.tenant.pk, document_id=doc.pk)
        return Response({"status": "queued", "document_id": doc.pk})


class AIAgentListAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "ai_agents.manage" if self.request.method == "POST" else "ai_agents.view"
        return super().get_permissions()

    def get(self, request):
        qs = AIAgent.objects.filter(tenant=request.tenant).prefetch_related("knowledge_bases").order_by("name", "id")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([
            {
                "id": a.id,
                "public_id": str(a.public_id),
                "name": a.name,
                "is_active": a.is_active,
                "chat_provider": a.chat_provider,
                "chat_model": a.chat_model,
                "channel_id": a.channel_id,
                "knowledge_base_ids": list(
                    a.knowledge_bases.values_list("id", flat=True)
                ),
            }
            for a in page
        ])

    def post(self, request):
        channel = None
        channel_id = request.data.get("channel_id")
        if channel_id not in (None, ""):
            channel = get_object_or_404(
                Channel.objects.filter(tenant=request.tenant), pk=channel_id
            )
        try:
            agent = services.create_agent(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=request.data.get("name"),
                instructions=request.data.get("instructions", ""),
                description=request.data.get("description", ""),
                personality=request.data.get("personality", ""),
                chat_provider=request.data.get(
                    "chat_provider", AIAgent.ChatProvider.LEGACY
                ),
                chat_model=request.data.get("chat_model", ""),
                chat_base_url=request.data.get("chat_base_url", ""),
                chat_api_key=request.data.get("chat_api_key", ""),
                channel=channel,
                temperature=request.data.get("temperature", "0.30"),
                max_tokens_per_day=request.data.get("max_tokens_per_day", 50000),
                max_context_tokens=request.data.get("max_context_tokens", 8192),
                input_cost_per_1k=request.data.get("input_cost_per_1k", 0),
                output_cost_per_1k=request.data.get("output_cost_per_1k", 0),
                knowledge_base_ids=request.data.get("knowledge_base_ids") or [],
                is_active=request.data.get("is_active", True),
            )
        except DjangoValidationError as exc:
            return _err(exc)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        return Response(
            {
                "id": agent.id,
                "public_id": str(agent.public_id),
                "name": agent.name,
                "is_active": agent.is_active,
                "chat_provider": agent.chat_provider,
                "chat_model": agent.chat_model,
                "channel_id": agent.channel_id,
            },
            status=201,
        )


class AIAgentRunAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "ai_agents.manage"

    def post(self, request, public_id):
        agent = get_object_or_404(AIAgent.objects.filter(tenant=request.tenant), public_id=public_id)
        query = str(request.data.get("query") or "").strip()
        if not query:
            return Response({"error": {"code": "validation_error", "message": ["O campo query e obrigatorio."], "details": {}}}, status=400)
        try:
            execution = services.run_agent(tenant=request.tenant, agent=agent, actor=request.user, query=query, trigger=AIAgentExecution.Trigger.MANUAL)
        except DjangoValidationError as exc:
            return _err(exc)
        return Response({
            "execution_id": str(execution.public_id),
            "status": execution.status,
            "result_summary": execution.result_summary,
            "prompt_tokens": execution.prompt_tokens,
            "completion_tokens": execution.completion_tokens,
            "cost": str(execution.cost),
        })


class AIAgentDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "ai_agents.manage"

    def patch(self, request, public_id):
        agent = get_object_or_404(AIAgent.objects.filter(tenant=request.tenant), public_id=public_id)
        fields = {}
        for key in (
            "name",
            "instructions",
            "description",
            "personality",
            "is_active",
            "max_tokens_per_day",
            "temperature",
            "handoff_rules",
            "chat_provider",
            "chat_model",
            "chat_base_url",
            "chat_api_key",
            "max_context_tokens",
            "input_cost_per_1k",
            "output_cost_per_1k",
        ):
            if key in request.data:
                fields[key] = request.data.get(key)
        if "channel_id" in request.data:
            channel_id = request.data.get("channel_id")
            fields["channel"] = (
                get_object_or_404(
                    Channel.objects.filter(tenant=request.tenant), pk=channel_id
                )
                if channel_id not in (None, "")
                else None
            )
        if "knowledge_base_ids" in request.data:
            fields["knowledge_base_ids"] = request.data.get("knowledge_base_ids") or []
        try:
            agent = services.update_agent(
                tenant=request.tenant,
                agent=agent,
                actor=request.user,
                membership=request.membership,
                **fields,
            )
        except DjangoValidationError as exc:
            return _err(exc)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        return Response({
            "public_id": str(agent.public_id),
            "name": agent.name,
            "is_active": agent.is_active,
            "chat_provider": agent.chat_provider,
            "chat_model": agent.chat_model,
            "channel_id": agent.channel_id,
            "max_tokens_per_day": agent.max_tokens_per_day,
            "temperature": str(agent.temperature),
            "knowledge_base_ids": list(agent.knowledge_bases.values_list("id", flat=True)),
        })

    def delete(self, request, public_id):
        agent = get_object_or_404(AIAgent.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            services.delete_agent(tenant=request.tenant, agent=agent, actor=request.user, membership=request.membership)
        except DjangoPermissionDenied as exc:
            return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
        return Response(status=204)


class AIAgentExecutionListAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "ai_costs.view"

    def get(self, request):
        qs = AIAgentExecution.objects.filter(tenant=request.tenant).select_related("ai_agent").order_by("-created_at")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([
            {
                "id": str(e.public_id),
                "agent": e.ai_agent.name,
                "status": e.status,
                "trigger": e.trigger,
                "prompt_tokens": e.prompt_tokens,
                "completion_tokens": e.completion_tokens,
                "cost": str(e.cost),
                "created_at": e.created_at,
                "result_summary": e.result_summary,
            }
            for e in page
        ])
