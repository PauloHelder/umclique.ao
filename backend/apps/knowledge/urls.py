from django.urls import path

from . import views

app_name = "knowledge"

urlpatterns = [
    path("", views.KnowledgeHomeView.as_view(), name="home"),
    path("bases/new/", views.KnowledgeBaseCreateView.as_view(), name="kb_create"),
    path("bases/<int:kb_id>/toggle/", views.KnowledgeBaseToggleView.as_view(), name="kb_toggle"),
    path("bases/<int:kb_id>/documents/new/", views.KnowledgeDocumentCreateView.as_view(), name="document_create"),
    path("documents/<int:doc_id>/process/", views.KnowledgeDocumentProcessView.as_view(), name="document_process"),
    path("documents/<int:doc_id>/delete/", views.KnowledgeDocumentDeleteView.as_view(), name="document_delete"),
    path("agents/new/", views.AIAgentCreateView.as_view(), name="agent_create"),
    path("agents/<uuid:public_id>/toggle/", views.AIAgentToggleView.as_view(), name="agent_toggle"),
]
