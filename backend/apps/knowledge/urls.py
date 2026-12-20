from django.urls import path

from . import views

app_name = "knowledge"

urlpatterns = [
    path("", views.KnowledgeHomeView.as_view(), name="home"),
    path("bases/new/", views.KnowledgeBaseCreateView.as_view(), name="kb_create"),
    path("bases/<int:kb_id>/documents/new/", views.KnowledgeDocumentCreateView.as_view(), name="document_create"),
    path("agents/new/", views.AIAgentCreateView.as_view(), name="agent_create"),
]
