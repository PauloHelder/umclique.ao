from django.urls import path

from . import api

app_name = "knowledge_api"

urlpatterns = [
    path("knowledge-bases/", api.KnowledgeBaseListAPIView.as_view(), name="kb_list"),
    path("knowledge-bases/<int:kb_id>/", api.KnowledgeBaseDetailAPIView.as_view(), name="kb_detail"),
    path("knowledge-bases/<int:kb_id>/documents/", api.KnowledgeDocumentListAPIView.as_view(), name="kb_documents"),
    path("knowledge-documents/<int:doc_id>/", api.KnowledgeDocumentDetailAPIView.as_view(), name="kb_document_detail"),
    path("knowledge-documents/<int:doc_id>/process/", api.KnowledgeDocumentProcessAPIView.as_view(), name="kb_document_process"),
    path("ai-agents/", api.AIAgentListAPIView.as_view(), name="agent_list"),
    path("ai-agents/<uuid:public_id>/", api.AIAgentDetailAPIView.as_view(), name="agent_detail"),
    path("ai-agents/<uuid:public_id>/run/", api.AIAgentRunAPIView.as_view(), name="agent_run"),
    path("ai-executions/", api.AIAgentExecutionListAPIView.as_view(), name="execution_list"),
]
