"""API REST do Unified Inbox (API_SPECIFICATION.md §4.3).

Contratos: `GET /conversations/`, `GET /conversations/{id}/`,
`POST /conversations/{id}/messages/` (com `Idempotency-Key`), `/assign/`,
`/transfer/`, `/close/` e `/reopen/`. Todas as rotas exigem token, organização activa
(`X-Organization-ID`) e a permissão correspondente em `PERMISSIONS_MATRIX.md`.
"""

import uuid

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.core.api.exceptions import error_body
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from apps.organizations.models import Membership
from apps.organizations.permissions import has_permission

from . import inbox_services
from .models import Conversation, Message
from .services import MessageIdempotencyConflict

IDEMPOTENCY_HEADER = "Idempotency-Key"
MAX_IDEMPOTENCY_KEY_LENGTH = 80


# --- Serializers ------------------------------------------------------------


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["public_id", "full_name", "email"]


class ChannelSummarySerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    name = serializers.CharField()
    type = serializers.CharField()


class ContactSummarySerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    full_name = serializers.CharField()
    phone = serializers.CharField()
    email = serializers.CharField()


class LabelSerializer(serializers.Serializer):
    name = serializers.SerializerMethodField()
    color = serializers.SerializerMethodField()

    def get_name(self, obj) -> str:
        return obj.tag.name

    def get_color(self, obj) -> str:
        return obj.tag.color


class MessageSerializer(serializers.ModelSerializer):
    sender = UserSummarySerializer(read_only=True)

    class Meta:
        model = Message
        fields = [
            "public_id",
            "conversation",
            "direction",
            "sender_type",
            "sender",
            "message_type",
            "body",
            "status",
            "error_message",
            "client_message_id",
            "provider_message_id",
            "created_at",
        ]
        read_only_fields = fields


class ConversationSerializer(serializers.ModelSerializer):
    channel = ChannelSummarySerializer(read_only=True)
    contact = ContactSummarySerializer(read_only=True)
    assigned_to = UserSummarySerializer(read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    labels = LabelSerializer(source="labels.all", many=True, read_only=True)

    class Meta:
        model = Conversation
        fields = [
            "public_id",
            "channel",
            "contact",
            "status",
            "status_display",
            "assigned_to",
            "is_unread",
            "last_message_preview",
            "last_message_at",
            "opened_at",
            "first_response_at",
            "resolved_at",
            "closed_at",
            "labels",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


# --- Helpers ----------------------------------------------------------------


def _validation_error(message: str):
    raise ValidationError({"detail": [message]})


def _from_django_validation(exc: DjangoValidationError):
    raise ValidationError({"detail": list(exc.messages)}) from exc


def _resolve_member(request, raw) -> User | None:
    """Resolve um membro activo da organização activa por public_id, email ou id."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    member_ids = Membership.objects.filter(
        organization=request.organization, status=Membership.Status.ACTIVE
    ).values_list("user_id", flat=True)
    users = User.objects.filter(pk__in=list(member_ids))
    try:
        uuid.UUID(text)
    except ValueError:
        pass
    else:
        member = users.filter(public_id=text).first()
        if member is not None:
            return member
    if "@" in text:
        member = users.filter(email__iexact=text).first()
        if member is not None:
            return member
    if text.isdigit():
        member = users.filter(pk=int(text)).first()
        if member is not None:
            return member
    raise ValidationError({"detail": ["O utilizador indicado não é membro activo da organização."]})


def _visible_queryset(request):
    queryset = inbox_services.default_ordering(inbox_services.conversation_queryset())
    return inbox_services.visible_conversations(queryset, request.user, request.membership)


def _get_conversation(request, public_id) -> Conversation:
    return get_object_or_404(_visible_queryset(request), public_id=public_id)


def _require_permission(request, key: str) -> None:
    if not has_permission(request.user, key, request.membership):
        raise PermissionDenied("Não tens permissão para esta acção no inbox.")


# --- Endpoints --------------------------------------------------------------


class ConversationListAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "inbox.view"

    def get(self, request):
        params = request.query_params.copy()
        assigned_raw = (params.get("assigned_to") or "").strip()
        extra_assignee = None
        if assigned_raw and assigned_raw not in ("me", "unassigned", "none", "assigned"):
            extra_assignee = _resolve_member(request, assigned_raw)
            params.pop("assigned_to", None)
        queryset = inbox_services.filter_conversations(
            _visible_queryset(request), params, request.user
        )
        if extra_assignee is not None:
            queryset = queryset.filter(assigned_to=extra_assignee)
        paginator = self._paginator()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = ConversationSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @staticmethod
    def _paginator():
        from apps.core.api.pagination import StandardPagination

        return StandardPagination()


class ConversationDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "inbox.view"

    def get(self, request, public_id):
        conversation = _get_conversation(request, public_id)
        return Response(ConversationSerializer(conversation).data)


class ConversationMessagesAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "inbox.reply"

    def post(self, request, public_id):
        conversation = _get_conversation(request, public_id)
        key = (request.headers.get(IDEMPOTENCY_HEADER) or "").strip()
        if not key:
            _validation_error("O cabeçalho Idempotency-Key é obrigatório.")
        if len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
            _validation_error(
                f"Idempotency-Key não pode ter mais de {MAX_IDEMPOTENCY_KEY_LENGTH} caracteres."
            )
        body = request.data.get("body")
        if body is None:
            body = request.data.get("text", "")
        if not isinstance(body, str):
            _validation_error("O campo `body` tem de ser texto.")
        try:
            message = inbox_services.reply_to_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                body=body,
                client_message_id=key,
                organization=request.organization,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except MessageIdempotencyConflict as exc:
            return Response(
                error_body("duplicate", str(exc)), status=status.HTTP_409_CONFLICT
            )
        return Response(MessageSerializer(message).data, status=status.HTTP_201_CREATED)


class ConversationAssignAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "inbox.assign"

    def post(self, request, public_id):
        conversation = _get_conversation(request, public_id)
        if "assigned_to" in request.data:
            raw = request.data.get("assigned_to")
        elif "user" in request.data:
            raw = request.data.get("user")
        else:
            _validation_error("Indica `assigned_to` (ou null para remover o responsável).")
        target = _resolve_member(request, raw)
        try:
            conversation = inbox_services.assign_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                to_user=target,
                organization=request.organization,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        return Response(ConversationSerializer(conversation).data)


class ConversationTransferAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "inbox.transfer"

    def post(self, request, public_id):
        conversation = _get_conversation(request, public_id)
        raw = request.data.get("to_user")
        if raw is None:
            raw = request.data.get("assigned_to")
        if raw in (None, ""):
            _validation_error("Indica `to_user` para transferir a conversa.")
        target = _resolve_member(request, raw)
        try:
            conversation = inbox_services.transfer_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                to_user=target,
                organization=request.organization,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        return Response(ConversationSerializer(conversation).data)


class ConversationCloseAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission]

    def post(self, request, public_id):
        conversation = _get_conversation(request, public_id)
        target = (request.data.get("status") or Conversation.Status.CLOSED).strip()
        if target not in Conversation.Status.values:
            _validation_error("Estado de conversa inválido.")
        key = (
            "inbox.reopen"
            if target == Conversation.Status.OPEN
            and conversation.status != Conversation.Status.OPEN
            else "inbox.close"
        )
        _require_permission(request, key)
        try:
            conversation = inbox_services.transition_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                target_status=target,
                organization=request.organization,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied:
            raise PermissionDenied("Não tens permissão para alterar o estado desta conversa.")
        return Response(ConversationSerializer(conversation).data)


class ConversationReopenAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "inbox.reopen"

    def post(self, request, public_id):
        conversation = _get_conversation(request, public_id)
        try:
            conversation = inbox_services.transition_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                target_status=Conversation.Status.OPEN,
                organization=request.organization,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied:
            raise PermissionDenied("Não tens permissão para reabrir esta conversa.")
        return Response(ConversationSerializer(conversation).data)
