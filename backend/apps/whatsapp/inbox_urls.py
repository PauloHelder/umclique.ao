from django.urls import path

from . import inbox_views

app_name = "inbox"

urlpatterns = [
    path("", inbox_views.ConversationListView.as_view(), name="conversation_list"),
    path(
        "partials/list/",
        inbox_views.ConversationListPanelView.as_view(),
        name="conversation_list_panel",
    ),
    path(
        "<uuid:public_id>/",
        inbox_views.ConversationDetailView.as_view(),
        name="conversation_detail",
    ),
    path(
        "<uuid:public_id>/messages/",
        inbox_views.ConversationMessagesView.as_view(),
        name="conversation_messages",
    ),
    path(
        "<uuid:public_id>/context/",
        inbox_views.ConversationContextView.as_view(),
        name="conversation_context",
    ),
    path(
        "<uuid:public_id>/ai/resume/",
        inbox_views.ConversationResumeAIView.as_view(),
        name="conversation_resume_ai",
    ),
    path(
        "<uuid:public_id>/send/",
        inbox_views.ConversationSendView.as_view(),
        name="conversation_send",
    ),
    path(
        "<uuid:public_id>/assign/",
        inbox_views.ConversationAssignView.as_view(),
        name="conversation_assign",
    ),
    path(
        "<uuid:public_id>/transfer/",
        inbox_views.ConversationTransferView.as_view(),
        name="conversation_transfer",
    ),
    path(
        "<uuid:public_id>/close/",
        inbox_views.ConversationCloseView.as_view(),
        name="conversation_close",
    ),
    path(
        "<uuid:public_id>/reopen/",
        inbox_views.ConversationReopenView.as_view(),
        name="conversation_reopen",
    ),
    path(
        "<uuid:public_id>/notes/",
        inbox_views.ConversationNoteView.as_view(),
        name="conversation_note",
    ),
    path(
        "<uuid:public_id>/labels/",
        inbox_views.ConversationLabelsView.as_view(),
        name="conversation_labels",
    ),
]
