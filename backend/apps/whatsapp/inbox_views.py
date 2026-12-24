"""Unified Inbox — interface web (PRD Módulo 05 / Sprint 06).

Lista de conversas, interface de chat em três áreas, envio, atribuição, transferência,
notas internas, etiquetas, estados e actualização quase em tempo real por polling HTMX.
"""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from apps.appointments.models import Appointment
from apps.crm.models import ContactTag
from apps.knowledge.models import AIAgent
from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import inbox_services
from .inbox_forms import (
    AssignForm,
    InternalNoteForm,
    LabelsForm,
    ReplyForm,
    TransferForm,
)
from .models import Channel, Conversation, Message

PAGE_SIZE = 25
POLL_INTERVAL_MS = 3000


def _can(request, key: str) -> bool:
    return has_permission(request.user, key, request.membership)


def _is_agent(request) -> bool:
    membership = request.membership
    return bool(
        not getattr(request.user, "is_platform_admin", False)
        and membership is not None
        and membership.role is not None
        and membership.role.key == "agent"
    )


def _visible_queryset(request):
    queryset = inbox_services.default_ordering(inbox_services.conversation_queryset())
    return inbox_services.visible_conversations(queryset, request.user, request.membership)


def _scoped_conversation(request, public_id):
    return get_object_or_404(_visible_queryset(request), public_id=public_id)


def _query_string(params) -> str:
    copy = params.copy()
    copy.pop("page", None)
    copy.pop("active", None)
    return copy.urlencode()


def _panel_query(request, active_id: str = "") -> str:
    copy = request.GET.copy()
    copy.pop("active", None)
    encoded = copy.urlencode()
    if active_id:
        extra = f"active={active_id}"
        encoded = f"{encoded}&{extra}" if encoded else extra
    return encoded


def _list_panel_context(request, active_id: str = "") -> dict:
    visible = _visible_queryset(request)
    stats = inbox_services.conversation_stats(visible)
    filtered = inbox_services.filter_conversations(visible, request.GET, request.user)
    paginator = Paginator(filtered, PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page"))
    return {
        "page_obj": page_obj,
        "conversations": page_obj.object_list,
        "query_string": _query_string(request.GET),
        "panel_query": _panel_query(request, active_id=active_id),
        "active_conversation_id": active_id,
        "filters": request.GET,
        "statuses": Conversation.Status.choices,
        "channels": Channel.objects.filter(type=Channel.Type.WHATSAPP).order_by("name"),
        "labels": ContactTag.objects.order_by("name"),
        "stats": stats,
        "poll_interval_ms": POLL_INTERVAL_MS,
    }


def _status_actions(conversation: Conversation, *, can_close: bool, can_reopen: bool) -> list[dict]:
    status = conversation.status
    actions: list[dict] = []
    if status == Conversation.Status.OPEN:
        if can_close:
            actions.extend(
                [
                    {
                        "label": "Aguardar cliente",
                        "target": Conversation.Status.PENDING,
                        "endpoint": "inbox:conversation_close",
                        "variant": "secondary",
                    },
                    {
                        "label": "Resolver",
                        "target": Conversation.Status.RESOLVED,
                        "endpoint": "inbox:conversation_close",
                        "variant": "secondary",
                    },
                    {
                        "label": "Fechar",
                        "target": Conversation.Status.CLOSED,
                        "endpoint": "inbox:conversation_close",
                        "variant": "danger",
                    },
                ]
            )
    elif status == Conversation.Status.PENDING:
        if can_close:
            actions.extend(
                [
                    {
                        "label": "Retomar",
                        "target": Conversation.Status.OPEN,
                        "endpoint": "inbox:conversation_close",
                        "variant": "secondary",
                    },
                    {
                        "label": "Resolver",
                        "target": Conversation.Status.RESOLVED,
                        "endpoint": "inbox:conversation_close",
                        "variant": "secondary",
                    },
                    {
                        "label": "Fechar",
                        "target": Conversation.Status.CLOSED,
                        "endpoint": "inbox:conversation_close",
                        "variant": "danger",
                    },
                ]
            )
    elif status == Conversation.Status.RESOLVED:
        if can_reopen:
            actions.append(
                {
                    "label": "Reabrir",
                    "target": Conversation.Status.OPEN,
                    "endpoint": "inbox:conversation_reopen",
                    "variant": "secondary",
                }
            )
        if can_close:
            actions.append(
                {
                    "label": "Fechar",
                    "target": Conversation.Status.CLOSED,
                    "endpoint": "inbox:conversation_close",
                    "variant": "danger",
                }
            )
    elif status == Conversation.Status.CLOSED and can_reopen:
        actions.append(
            {
                "label": "Reabrir",
                "target": Conversation.Status.OPEN,
                "endpoint": "inbox:conversation_reopen",
                "variant": "secondary",
            }
        )
    return actions


CONTEXT_TABS = ("contacto", "historico", "marcacoes", "agente")


def _context_tab_context(request, conversation: Conversation, tab: str) -> dict:
    """Dados do painel de contexto (off-canvas) por separador, sempre no tenant activo."""
    tenant = request.tenant
    contact = conversation.contact
    context: dict = {
        "conversation": conversation,
        "contact": contact,
        "active_context_tab": tab if tab in CONTEXT_TABS else "contacto",
    }
    if tab == "historico":
        can_close = _can(request, "inbox.close")
        can_reopen = _can(request, "inbox.reopen")
        members = inbox_services.assignable_members(request.organization)
        label_ids = [link.tag_id for link in conversation.labels.all()]
        context.update(
            assignments=conversation.assignments.select_related(
                "from_user", "to_user", "actor"
            )[:20],
            assign_form=AssignForm(
                members=members, initial={"assigned_to": conversation.assigned_to_id}
            ),
            transfer_form=TransferForm(members=members),
            labels_form=LabelsForm(initial={"tags": label_ids}),
            can_assign=_can(request, "inbox.assign"),
            can_transfer=_can(request, "inbox.transfer"),
            can_notes=_can(request, "inbox.notes"),
            can_labels=_can(request, "inbox.reply"),
            can_close=can_close,
            can_reopen=can_reopen,
            status_actions=_status_actions(
                conversation, can_close=can_close, can_reopen=can_reopen
            ),
        )
        return context
    if tab == "marcacoes":
        context["can_view_appointments"] = _can(request, "appointments.view")
        if context["can_view_appointments"]:
            context["appointments"] = list(
                Appointment.objects.filter(
                    tenant=tenant, contact=contact
                )
                .select_related("service", "professional")
                .order_by("-start_at", "-id")[:15]
            )
        else:
            context["appointments"] = []
        return context
    if tab == "agente":
        agent = (
            AIAgent.objects.filter(tenant=tenant, channel=conversation.channel, is_active=True)
            .prefetch_related("knowledge_bases")
            .first()
        )
        context.update(
            agent=agent,
            executions=list(
                conversation.ai_executions.select_related("ai_agent").order_by(
                    "-created_at", "-id"
                )[:10]
            )
            if hasattr(conversation, "ai_executions")
            else [],
            can_resume_ai=_can(request, "inbox.reply") and conversation.ai_paused,
            can_view_agent=agent is not None and _can(request, "ai_agents.view"),
        )
        return context
    return context


def _detail_context(request, conversation: Conversation) -> dict:
    can_reply = _can(request, "inbox.reply")
    can_assign = _can(request, "inbox.assign")
    can_transfer = _can(request, "inbox.transfer")
    can_notes = _can(request, "inbox.notes")
    can_close = _can(request, "inbox.close")
    can_reopen = _can(request, "inbox.reopen")
    owns = conversation.assigned_to_id == request.user.pk
    if _is_agent(request):
        can_close = can_close and owns
        can_transfer = can_transfer and owns
    context = {
        "conversation": conversation,
        "contact": conversation.contact,
        "timeline": inbox_services.conversation_timeline(conversation),
        "reply_form": ReplyForm(),
        "note_form": InternalNoteForm(),
        "can_reply": can_reply,
        "can_assign": can_assign,
        "can_transfer": can_transfer,
        "can_notes": can_notes,
        "can_close": can_close,
        "can_reopen": can_reopen,
        "can_labels": can_reply,
        "is_active_status": conversation.status
        in (Conversation.Status.OPEN, Conversation.Status.PENDING),
        "poll_interval_ms": POLL_INTERVAL_MS,
        "context_tabs": [
            {"key": "contacto", "label": "Contacto"},
            {"key": "historico", "label": "Histórico"},
            {"key": "marcacoes", "label": "Marcações"},
            {"key": "agente", "label": "Agente"},
        ],
    }
    # Dados iniciais do painel de contexto (Contacto/Histórico/Agente pré-renderizados).
    context.update(_context_tab_context(request, conversation, "historico"))
    context.update(_context_tab_context(request, conversation, "agente"))
    context["initial_context_tab"] = "contacto"
    context.update(_list_panel_context(request, active_id=str(conversation.public_id)))
    return context


# --- Listagem e detalhe -----------------------------------------------------


class ConversationListView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.view"
    template_name = "inbox/list.html"

    def get(self, request):
        context = _list_panel_context(request)
        return render(request, self.template_name, context)


class ConversationListPanelView(TenantPermissionRequiredMixin, View):
    """Fragmento HTMX da lista de conversas (polling para actualizações)."""

    permission_key = "inbox.view"
    template_name = "inbox/_conversation_list.html"

    def get(self, request):
        active_id = request.GET.get("active", "").strip()
        return render(request, self.template_name, _list_panel_context(request, active_id))


class ConversationDetailView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.view"
    template_name = "inbox/detail.html"

    def get(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        if _can(request, "inbox.reply"):
            inbox_services.mark_conversation_read(tenant=request.tenant, conversation=conversation)
        return render(request, self.template_name, _detail_context(request, conversation))


class ConversationMessagesView(TenantPermissionRequiredMixin, View):
    """Fragmento HTMX com mensagens + notas internas (actualização quase em tempo real)."""

    permission_key = "inbox.view"
    http_method_names = ["get"]

    def get(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        return render(
            request,
            "inbox/_messages.html",
            {
                "conversation": conversation,
                "timeline": inbox_services.conversation_timeline(conversation),
                "poll_interval_ms": POLL_INTERVAL_MS,
            },
        )


class ConversationContextView(TenantPermissionRequiredMixin, View):
    """Fragmento HTMX lazy do painel de contexto (Contacto/Histórico/Marcações/Agente)."""

    permission_key = "inbox.view"
    http_method_names = ["get"]
    templates = {
        "contacto": "inbox/_context_contacto.html",
        "historico": "inbox/_context_historico.html",
        "marcacoes": "inbox/_context_marcacoes.html",
        "agente": "inbox/_context_agente.html",
    }

    def get(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        tab = (request.GET.get("tab") or "contacto").strip()
        if tab not in self.templates:
            tab = "contacto"
        return render(
            request,
            self.templates[tab],
            _context_tab_context(request, conversation, tab),
        )


class ConversationResumeAIView(TenantPermissionRequiredMixin, View):
    """Reautoriza a IA na conversa depois de um handoff (remove pausa)."""

    permission_key = "inbox.reply"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        try:
            inbox_services.resume_ai_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                organization=request.organization,
                membership=request.membership,
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "IA reautorizada nesta conversa.")
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)


# --- Acções sobre a conversa ------------------------------------------------


class ConversationSendView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.reply"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        form = ReplyForm(request.POST)
        if not form.is_valid():
            messages.error(request, "A mensagem é inválida ou está vazia.")
            return redirect("inbox:conversation_detail", public_id=conversation.public_id)
        try:
            message = inbox_services.reply_to_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                body=form.cleaned_data["body"],
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            if message.status == Message.Status.FAILED:
                messages.error(
                    request,
                    "A mensagem não foi enviada: "
                    f"{message.error_message or 'falha no provedor.'}",
                )
            else:
                messages.success(request, "Mensagem registada para envio.")
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)


class ConversationAssignView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.assign"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        members = inbox_services.assignable_members(request.organization)
        form = AssignForm(request.POST, members=members)
        if not form.is_valid():
            messages.error(request, "Responsável inválido.")
            return redirect("inbox:conversation_detail", public_id=conversation.public_id)
        target = form.cleaned_data["assigned_to"]
        try:
            inbox_services.assign_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                to_user=target,
                organization=request.organization,
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            if target is None:
                messages.success(request, "Conversa sem responsável.")
            else:
                messages.success(request, f"Conversa atribuída a {target.full_name or target.email}.")
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)


class ConversationTransferView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.transfer"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        members = inbox_services.assignable_members(request.organization)
        form = TransferForm(request.POST, members=members)
        if not form.is_valid():
            messages.error(request, "Escolhe um membro válido para a transferência.")
            return redirect("inbox:conversation_detail", public_id=conversation.public_id)
        target = form.cleaned_data["to_user"]
        try:
            inbox_services.transfer_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                to_user=target,
                organization=request.organization,
                membership=request.membership,
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, f"Conversa transferida para {target.full_name or target.email}.")
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)


class ConversationCloseView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.close"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        target = (request.POST.get("status") or Conversation.Status.CLOSED).strip()
        try:
            conversation = inbox_services.transition_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                target_status=target,
                organization=request.organization,
                membership=request.membership,
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(
                request, f"Estado da conversa: {conversation.get_status_display().lower()}."
            )
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)


class ConversationReopenView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.reopen"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        try:
            inbox_services.transition_conversation(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                target_status=Conversation.Status.OPEN,
                organization=request.organization,
                membership=request.membership,
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Conversa reaberta.")
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)


class ConversationNoteView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.notes"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        form = InternalNoteForm(request.POST)
        if not form.is_valid():
            messages.error(request, "A nota interna é inválida ou está vazia.")
            return redirect("inbox:conversation_detail", public_id=conversation.public_id)
        try:
            inbox_services.add_internal_note(
                tenant=request.tenant,
                conversation=conversation,
                author=request.user,
                body=form.cleaned_data["body"],
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(request, "Nota interna adicionada.")
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)


class ConversationLabelsView(TenantPermissionRequiredMixin, View):
    permission_key = "inbox.reply"
    http_method_names = ["post"]

    def post(self, request, public_id):
        conversation = _scoped_conversation(request, public_id)
        form = LabelsForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Etiquetas inválidas.")
            return redirect("inbox:conversation_detail", public_id=conversation.public_id)
        try:
            tags = inbox_services.set_conversation_labels(
                tenant=request.tenant,
                conversation=conversation,
                actor=request.user,
                tag_ids=[tag.pk for tag in form.cleaned_data["tags"]],
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            messages.success(
                request,
                "Etiquetas actualizadas." if tags else "Etiquetas removidas.",
            )
        return redirect("inbox:conversation_detail", public_id=conversation.public_id)
