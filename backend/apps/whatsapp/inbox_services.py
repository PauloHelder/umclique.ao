"""Serviços do Unified Inbox (PRD Módulo 05 / Sprint 06).

O envio reutiliza `services.send_message` (mesma janela de atendimento, idempotência e
fila Celery do Sprint 05). Toda a escrita recebe o `tenant` explícito e corre dentro de
`tenant_context`; o âmbito do atendente é aplicado aqui e não apenas na interface
(PERMISSIONS_MATRIX.md §3.6 — nunca confiar apenas na UI).
"""

import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, F, Prefetch, Q
from django.utils import timezone

from apps.accounts.models import User
from apps.crm.models import Activity, ContactTag
from apps.crm.services import log_activity
from apps.notifications.services import notify
from apps.organizations.models import Membership, Organization
from apps.organizations.permissions import has_permission
from apps.tenants.context import tenant_context

from . import services as whatsapp_services
from .models import (
    Conversation,
    ConversationAssignment,
    ConversationLabel,
    InternalNote,
    Message,
)

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = (Conversation.Status.OPEN, Conversation.Status.PENDING)
ALLOWED_TRANSITIONS = {
    Conversation.Status.OPEN: {
        Conversation.Status.PENDING,
        Conversation.Status.RESOLVED,
        Conversation.Status.CLOSED,
    },
    Conversation.Status.PENDING: {
        Conversation.Status.OPEN,
        Conversation.Status.RESOLVED,
        Conversation.Status.CLOSED,
    },
    Conversation.Status.RESOLVED: {
        Conversation.Status.OPEN,
        Conversation.Status.CLOSED,
    },
    Conversation.Status.CLOSED: {
        Conversation.Status.OPEN,
    },
}
STATUS_LABELS = dict(Conversation.Status.choices)


def _assert_tenant(tenant, obj, label: str = "O registo") -> None:
    if obj.tenant_id != tenant.pk:
        from apps.tenants.exceptions import TenantMismatch

        raise TenantMismatch(f"{label} não pertence ao tenant indicado.")


def _is_agent(user, membership) -> bool:
    if getattr(user, "is_platform_admin", False):
        return False
    if membership is None or membership.role is None:
        return False
    return membership.role.key == "agent"


def _resolve_organization(tenant, organization=None):
    if organization is not None:
        return organization
    return Organization.objects.filter(tenant=tenant).first()


def _resolve_membership(tenant, actor, membership=None, organization=None):
    if membership is not None:
        return membership
    organization = _resolve_organization(tenant, organization)
    if organization is None or actor is None:
        return None
    return (
        Membership.objects.filter(
            organization=organization,
            user=actor,
            status=Membership.Status.ACTIVE,
        )
        .select_related("role")
        .first()
    )


def _require_permission(tenant, actor, membership, key: str, organization=None) -> None:
    with tenant_context(tenant):
        membership = _resolve_membership(tenant, actor, membership, organization)
        if not has_permission(actor, key, membership):
            raise PermissionDenied("Não tens permissão para esta acção no inbox.")


# --- Leitura, âmbito e filtros ---------------------------------------------


def conversation_queryset():
    """Conversas com relações carregadas para listagem/detalhe (sem N+1)."""
    return Conversation.objects.select_related("channel", "contact", "assigned_to").prefetch_related(
        Prefetch(
            "labels",
            queryset=ConversationLabel.objects.select_related("tag").order_by(
                "tag__name", "id"
            ),
        )
    )


def visible_conversations(queryset, user, membership):
    """Âmbito de leitura do atendente: conversas atribuídas a si ou abertas sem responsável.

    Supervisores, administradores, owner e perfis de leitura (marketing/analista) vêem
    todas as conversas do tenant (PERMISSIONS_MATRIX.md Módulo 05).
    """
    if _is_agent(user, membership):
        return queryset.filter(
            Q(assigned_to=user)
            | Q(assigned_to__isnull=True, status=Conversation.Status.OPEN)
        )
    return queryset


def filter_conversations(queryset, params, user):
    """Aplica filtros de pesquisa da listagem (estado, responsável, canal, etiqueta, texto)."""
    status = (params.get("status") or "").strip()
    if status in Conversation.Status.values:
        queryset = queryset.filter(status=status)

    assignment = (params.get("assignment") or "").strip()
    if assignment == "mine":
        queryset = queryset.filter(assigned_to=user)
    elif assignment == "unassigned":
        queryset = queryset.filter(assigned_to__isnull=True)
    elif assignment == "assigned":
        queryset = queryset.filter(assigned_to__isnull=False)

    assigned_to = (params.get("assigned_to") or "").strip()
    if assigned_to == "me":
        queryset = queryset.filter(assigned_to=user)
    elif assigned_to in ("unassigned", "none"):
        queryset = queryset.filter(assigned_to__isnull=True)
    elif assigned_to == "assigned":
        queryset = queryset.filter(assigned_to__isnull=False)
    elif assigned_to.isdigit():
        queryset = queryset.filter(assigned_to_id=int(assigned_to))

    channel = (params.get("channel") or "").strip()
    if channel.isdigit():
        queryset = queryset.filter(channel_id=int(channel))

    label = (params.get("label") or "").strip()
    if label.isdigit():
        queryset = queryset.filter(labels__tag_id=int(label)).distinct()

    if (params.get("unread") or "").strip() in ("1", "true", "on"):
        queryset = queryset.filter(is_unread=True)

    term = (params.get("q") or "").strip()
    if term:
        queryset = queryset.filter(
            Q(contact__first_name__icontains=term)
            | Q(contact__last_name__icontains=term)
            | Q(contact__phone__icontains=term)
            | Q(last_message_preview__icontains=term)
        )
    return queryset


def conversation_stats(queryset) -> dict:
    """Indicadores de atendimento calculados sobre o âmbito visível (sem filtros)."""
    return queryset.aggregate(
        total=Count("id"),
        open=Count("id", filter=Q(status=Conversation.Status.OPEN)),
        pending=Count("id", filter=Q(status=Conversation.Status.PENDING)),
        resolved=Count("id", filter=Q(status=Conversation.Status.RESOLVED)),
        closed=Count("id", filter=Q(status=Conversation.Status.CLOSED)),
        unread=Count("id", filter=Q(is_unread=True)),
        unassigned=Count(
            "id",
            filter=Q(assigned_to__isnull=True, status__in=ACTIVE_STATUSES),
        ),
    )


def default_ordering(queryset):
    return queryset.order_by(F("last_message_at").desc(nulls_last=True), "-id")


def assignable_members(organization):
    """Utilizadores com membership activa na organização (para atribuir/transferir)."""
    ids = Membership.objects.filter(
        organization=organization, status=Membership.Status.ACTIVE
    ).values_list("user_id", flat=True)
    return User.objects.filter(pk__in=list(ids)).order_by("full_name", "email")


def conversation_timeline(conversation) -> list[dict]:
    """Mensagens e notas internas intercaladas por ordem cronológica."""
    messages = conversation.messages.select_related("sender", "template").all()
    notes = conversation.internal_notes.select_related("author").all()
    items = [
        {
            "kind": "message",
            "created_at": message.created_at,
            "order": 0,
            "pk": message.pk,
            "message": message,
        }
        for message in messages
    ]
    items.extend(
        {
            "kind": "note",
            "created_at": note.created_at,
            "order": 1,
            "pk": note.pk,
            "note": note,
        }
        for note in notes
    )
    items.sort(key=lambda item: (item["created_at"], item["order"], item["pk"]))
    return items


def mark_conversation_read(*, tenant, conversation) -> Conversation:
    """Marca a conversa como lida (chamado ao abrir o detalhe por quem pode responder)."""
    _assert_tenant(tenant, conversation, "A conversa")
    with tenant_context(tenant):
        updated = Conversation.objects.filter(pk=conversation.pk, is_unread=True).update(
            is_unread=False, updated_at=timezone.now()
        )
        if updated:
            conversation.is_unread = False
        return conversation


# --- Escrita: resposta, notas, etiquetas ------------------------------------


def reply_to_conversation(
    *,
    tenant,
    conversation: Conversation,
    actor,
    body: str,
    client_message_id: str = "",
    organization=None,
    membership=None,
) -> Message:
    """Envia uma resposta de texto pelo pipeline WhatsApp existente (Sprint 05)."""
    _assert_tenant(tenant, conversation, "A conversa")
    _require_permission(tenant, actor, membership, "inbox.reply", organization)
    body = (body or "").strip()
    if not body:
        raise ValidationError("A mensagem não pode estar vazia.")
    if len(body) > 4096:
        raise ValidationError("A mensagem não pode ter mais de 4096 caracteres.")
    with tenant_context(tenant):
        message = whatsapp_services.send_message(
            tenant=tenant,
            conversation=conversation,
            sender=actor,
            body=body,
            message_type=Message.MessageType.TEXT,
            client_message_id=client_message_id,
            sender_type=Message.SenderType.AGENT,
        )
        # Uma resposta humana pausa respostas automáticas tardias da IA.
        Conversation.objects.filter(pk=conversation.pk).update(
            ai_paused=True, updated_at=timezone.now()
        )
        conversation.ai_paused = True
        return message


def resume_ai_conversation(
    *,
    tenant,
    conversation: Conversation,
    actor,
    organization=None,
    membership=None,
) -> Conversation:
    """Reautoriza a IA na conversa depois de um handoff (remove pausa e atribuição)."""
    _assert_tenant(tenant, conversation, "A conversa")
    with tenant_context(tenant):
        organization = _resolve_organization(tenant, organization)
        _require_permission(tenant, actor, membership, "inbox.reply", organization)
        with transaction.atomic():
            current = (
                Conversation.objects.select_for_update(of=("self",))
                .select_related("contact", "channel", "assigned_to")
                .get(pk=conversation.pk)
            )
            previous_assignee = current.assigned_to
            current.ai_paused = False
            current.assigned_to = None
            update_fields = ["ai_paused", "assigned_to", "updated_at"]
            if current.status == Conversation.Status.PENDING:
                current.status = Conversation.Status.OPEN
                update_fields.append("status")
            current.save(update_fields=update_fields)
            if previous_assignee is not None:
                ConversationAssignment.objects.create(
                    tenant=tenant,
                    conversation=current,
                    from_user=previous_assignee,
                    to_user=None,
                    action=ConversationAssignment.Action.UNASSIGNED,
                    actor=actor,
                )
            log_activity(
                tenant=tenant,
                contact=current.contact,
                type=Activity.Type.EDIT,
                description="IA reautorizada na conversa (atendimento automático retomado).",
                actor=actor,
                metadata={"conversation_id": str(current.public_id), "ai_paused": False},
            )
            return current


def add_internal_note(
    *,
    tenant,
    conversation: Conversation,
    author,
    body: str,
    organization=None,
    membership=None,
    enforce_permission: bool = True,
) -> InternalNote:
    _assert_tenant(tenant, conversation, "A conversa")
    if enforce_permission:
        _require_permission(tenant, author, membership, "inbox.notes", organization)
    body = (body or "").strip()
    if not body:
        raise ValidationError("A nota interna não pode estar vazia.")
    if len(body) > 5000:
        raise ValidationError("A nota interna não pode ter mais de 5000 caracteres.")
    with tenant_context(tenant):
        return InternalNote.objects.create(
            tenant=tenant,
            conversation=conversation,
            author=author,
            body=body,
        )


def set_conversation_labels(
    *,
    tenant,
    conversation: Conversation,
    actor,
    tag_ids,
    organization=None,
    membership=None,
) -> list[ContactTag]:
    """Substitui as etiquetas da conversa por `tag_ids` (validadas no tenant activo)."""
    _assert_tenant(tenant, conversation, "A conversa")
    _require_permission(tenant, actor, membership, "inbox.reply", organization)
    try:
        ids = {int(value) for value in tag_ids if str(value).strip()}
    except (TypeError, ValueError):
        raise ValidationError("Etiquetas inválidas.") from None
    with tenant_context(tenant):
        tags = list(ContactTag.objects.filter(pk__in=ids).order_by("name"))
        if len(tags) != len(ids):
            raise ValidationError("Uma ou mais etiquetas não pertencem à organização.")
        with transaction.atomic():
            ConversationLabel.objects.filter(conversation=conversation).exclude(
                tag_id__in=ids
            ).delete()
            existing = set(
                ConversationLabel.objects.filter(conversation=conversation).values_list(
                    "tag_id", flat=True
                )
            )
            for tag in tags:
                if tag.pk not in existing:
                    ConversationLabel.objects.create(
                        tenant=tenant, conversation=conversation, tag=tag
                    )
        return tags


# --- Escrita: atribuição, transferência e estados ---------------------------


def _display_user(user) -> str:
    if user is None:
        return "Sem responsável"
    return getattr(user, "full_name", "") or user.email


def _validate_assignee(tenant, organization, to_user) -> None:
    if to_user is None:
        return
    if organization is None:
        raise ValidationError("Organização não encontrada.")
    if not Membership.objects.filter(
        organization=organization,
        user=to_user,
        status=Membership.Status.ACTIVE,
    ).exists():
        raise ValidationError("O utilizador indicado não é membro activo da organização.")


def assign_conversation(
    *,
    tenant,
    conversation: Conversation,
    actor,
    to_user=None,
    organization=None,
    action: str | None = None,
    notify_assignee: bool = True,
    membership=None,
    required_permission: str | None = "inbox.assign",
) -> Conversation:
    """Atribui, transfere ou remove o responsável, preservando histórico e notificando."""
    _assert_tenant(tenant, conversation, "A conversa")
    with tenant_context(tenant):
        organization = _resolve_organization(tenant, organization)
        if required_permission:
            _require_permission(
                tenant, actor, membership, required_permission, organization
            )
        with transaction.atomic():
            current = (
                Conversation.objects.select_for_update(of=("self",))
                .select_related("contact", "channel", "assigned_to")
                .get(pk=conversation.pk)
            )
            previous = current.assigned_to
            if previous is not None and to_user is not None and previous.pk == to_user.pk:
                return current
            if previous is None and to_user is None:
                return current
            _validate_assignee(tenant, organization, to_user)
            if action is None:
                if to_user is None:
                    action = ConversationAssignment.Action.UNASSIGNED
                elif previous is None:
                    action = ConversationAssignment.Action.ASSIGNED
                else:
                    action = ConversationAssignment.Action.TRANSFERRED
            if action not in ConversationAssignment.Action.values:
                raise ValidationError("Acção de atribuição inválida.")

            current.assigned_to = to_user
            current.save(update_fields=["assigned_to", "updated_at"])
            ConversationAssignment.objects.create(
                tenant=tenant,
                conversation=current,
                from_user=previous,
                to_user=to_user,
                action=action,
                actor=actor,
            )
            if to_user is None:
                description = f"Conversa desatribuída (antes: {_display_user(previous)})."
            elif previous is None:
                description = f"Conversa atribuída a {_display_user(to_user)}."
            else:
                description = (
                    f"Conversa transferida de {_display_user(previous)} "
                    f"para {_display_user(to_user)}."
                )
            log_activity(
                tenant=tenant,
                contact=current.contact,
                type=Activity.Type.EDIT,
                description=description,
                actor=actor,
                metadata={
                    "conversation_id": str(current.public_id),
                    "action": action,
                    "from_user_id": previous.pk if previous else None,
                    "to_user_id": to_user.pk if to_user else None,
                },
            )

        if (
            notify_assignee
            and to_user is not None
            and getattr(to_user, "pk", None) != getattr(actor, "pk", None)
        ):
            try:
                notify(
                    tenant=tenant,
                    user=to_user,
                    type="conversation.assigned",
                    title="Nova conversa atribuída" if action == "assigned" else "Conversa transferida",
                    body=f"{current.contact} · {current.channel.name}",
                    link=f"/inbox/{current.public_id}/",
                )
            except Exception:
                logger.exception(
                    "Falha ao notificar o responsável da conversa %s", current.public_id
                )
        return current


def transfer_conversation(
    *,
    tenant,
    conversation: Conversation,
    actor,
    to_user,
    organization=None,
    membership=None,
) -> Conversation:
    """Transfere uma conversa. O atendente só pode transferir conversas suas."""
    _assert_tenant(tenant, conversation, "A conversa")
    if to_user is None:
        raise ValidationError("Indica o membro para quem queres transferir a conversa.")
    with tenant_context(tenant):
        organization = _resolve_organization(tenant, organization)
        _require_permission(tenant, actor, membership, "inbox.transfer", organization)
        membership = _resolve_membership(tenant, actor, membership, organization)
        current = Conversation.objects.select_related("assigned_to", "contact").get(
            pk=conversation.pk
        )
        if _is_agent(actor, membership) and current.assigned_to_id != actor.pk:
            raise PermissionDenied("Só podes transferir conversas que estão atribuídas a ti.")
        if current.assigned_to_id == to_user.pk:
            raise ValidationError("A conversa já está atribuída a esse membro.")
        action = (
            ConversationAssignment.Action.TRANSFERRED
            if current.assigned_to_id
            else ConversationAssignment.Action.ASSIGNED
        )
        return assign_conversation(
            tenant=tenant,
            conversation=current,
            actor=actor,
            to_user=to_user,
            organization=organization,
            action=action,
            membership=membership,
            required_permission=None,
        )


def transition_conversation(
    *,
    tenant,
    conversation: Conversation,
    actor,
    target_status: str,
    organization=None,
    membership=None,
    enforce_permission: bool = True,
) -> Conversation:
    """Aplica uma transição de estado validada (PRD Módulo 05 — tabela de transições)."""
    _assert_tenant(tenant, conversation, "A conversa")
    if target_status not in Conversation.Status.values:
        raise ValidationError("Estado de conversa inválido.")
    with tenant_context(tenant):
        organization = _resolve_organization(tenant, organization)
        if enforce_permission:
            membership = _resolve_membership(tenant, actor, membership, organization)
        with transaction.atomic():
            current = (
                Conversation.objects.select_for_update(of=("self",))
                .select_related("contact", "channel", "assigned_to")
                .get(pk=conversation.pk)
            )
            permission_key = (
                "inbox.reopen"
                if target_status == Conversation.Status.OPEN
                and current.status != Conversation.Status.OPEN
                else "inbox.close"
            )
            if enforce_permission and not has_permission(actor, permission_key, membership):
                raise PermissionDenied("Não tens permissão para alterar o estado desta conversa.")
            if current.status == target_status:
                return current
            previous_status = current.status
            allowed = ALLOWED_TRANSITIONS.get(current.status, set())
            if target_status not in allowed:
                raise ValidationError(
                    f"Transição inválida de «{STATUS_LABELS.get(current.status, current.status)}» "
                    f"para «{STATUS_LABELS.get(target_status, target_status)}»."
                )
            if (
                enforce_permission
                and _is_agent(actor, membership)
                and current.assigned_to_id != actor.pk
            ):
                raise PermissionDenied("Só podes fechar conversas que estão atribuídas a ti.")
            if target_status in ACTIVE_STATUSES:
                conflict = (
                    Conversation.objects.filter(
                        channel_id=current.channel_id,
                        contact_id=current.contact_id,
                        status__in=ACTIVE_STATUSES,
                    )
                    .exclude(pk=current.pk)
                    .exists()
                )
                if conflict:
                    raise ValidationError(
                        "Já existe outra conversa activa para este contacto neste canal."
                    )

            now = timezone.now()
            current.status = target_status
            current.updated_at = now
            update_fields = ["status", "updated_at"]
            if target_status == Conversation.Status.OPEN:
                current.resolved_at = None
                current.closed_at = None
                update_fields += ["resolved_at", "closed_at"]
            elif target_status == Conversation.Status.RESOLVED:
                current.resolved_at = now
                current.closed_at = None
                update_fields += ["resolved_at", "closed_at"]
            elif target_status == Conversation.Status.CLOSED:
                current.closed_at = now
                update_fields += ["closed_at"]
            current.save(update_fields=update_fields)
            log_activity(
                tenant=tenant,
                contact=current.contact,
                type=Activity.Type.EDIT,
                description=(
                    "Estado da conversa alterado para "
                    f"«{STATUS_LABELS.get(target_status, target_status)}»."
                ),
                actor=actor,
                metadata={
                    "conversation_id": str(current.public_id),
                    "status": target_status,
                },
            )
            from apps.automation import hooks as automation_hooks

            automation_hooks.entity_status_changed(
                tenant=tenant,
                entity_type="conversation",
                entity=current,
                from_status=previous_status,
                to_status=target_status,
            )
            return current
