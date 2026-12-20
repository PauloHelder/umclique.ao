"""CRM — interface web (contactos, etiquetas, campos personalizados, leads, tarefas)."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from .forms import (
    ContactFieldForm,
    ContactForm,
    ContactImportForm,
    ContactTagForm,
    LeadForm,
    NoteForm,
    TaskForm,
)
from .models import Contact, ContactField, ContactTag, Lead, Task
from .services import (
    add_note,
    anonymize_contact,
    complete_task,
    convert_lead,
    create_contact,
    create_contact_field,
    create_lead,
    create_tag,
    create_task,
    delete_contact,
    delete_tag,
    export_contacts_csv,
    filter_contacts,
    import_contacts_csv,
    scoped_contacts,
    scoped_leads,
    scoped_tasks,
    update_contact,
    update_contact_field,
    update_lead,
    update_task,
)

PAGE_SIZE = 25


def _can(request, key: str) -> bool:
    return has_permission(request.user, key, request.membership)


def _query_string(request) -> str:
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def _contacts_qs(request):
    qs = Contact.objects.select_related("owner").prefetch_related("tags")
    return scoped_contacts(qs, request.user, request.membership)


def _scoped_contact(request, public_id):
    return get_object_or_404(_contacts_qs(request), public_id=public_id)


def _member_owners(request):
    from apps.crm.forms import member_users

    return member_users(request.organization)


def _assignable_users(request):
    """Responsáveis que o utilizador pode escolher. O atendente só gere registos próprios
    (PERMISSIONS_MATRIX.md §4), portanto só se pode atribuir a si próprio."""
    users = _member_owners(request)
    membership = request.membership
    if (
        not getattr(request.user, "is_platform_admin", False)
        and membership is not None
        and membership.role is not None
        and membership.role.key == "agent"
    ):
        return users.filter(pk=request.user.pk)
    return users


# --- Contactos ---


class ContactListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "contacts.view"
    template_name = "crm/contacts/list.html"
    context_object_name = "contacts"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        return filter_contacts(_contacts_qs(self.request), self.request.GET)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        context.update(
            filters=request.GET,
            query_string=_query_string(request),
            statuses=Contact.Status.choices,
            owners=_member_owners(request),
            tags=ContactTag.objects.order_by("name"),
            can_create=_can(request, "contacts.create"),
            can_import=_can(request, "contacts.import"),
            can_export=_can(request, "contacts.export"),
            can_manage_tags=_can(request, "contacts.update"),
            can_manage_fields=_can(request, "custom_fields.manage"),
        )
        return context


class ContactCreateView(TenantPermissionRequiredMixin, CreateView):
    permission_key = "contacts.create"
    template_name = "crm/contacts/form.html"
    form_class = ContactForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(
            organization=self.request.organization,
            user=self.request.user,
            membership=self.request.membership,
            members=_assignable_users(self.request),
        )
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_edit"] = False
        return context

    def form_valid(self, form):
        contact = create_contact(
            tenant=self.request.tenant,
            actor=self.request.user,
            tags=form.cleaned_data["tags"],
            custom_fields=form.cleaned_custom_fields,
            **form.model_fields(),
        )
        messages.success(self.request, "Contacto criado.")
        return redirect("crm:contact_detail", public_id=contact.public_id)


class ContactDetailView(TenantPermissionRequiredMixin, DetailView):
    permission_key = "contacts.view"
    template_name = "crm/contacts/detail.html"
    context_object_name = "contact"

    def get_object(self, queryset=None):
        return _scoped_contact(self.request, self.kwargs["public_id"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        contact = self.object
        custom_values = []
        for definition in ContactField.objects.filter(is_active=True).order_by("position", "id"):
            if definition.key in (contact.custom_fields or {}):
                value = contact.custom_fields[definition.key]
                if isinstance(value, bool):
                    value = "Sim" if value else "Não"
                elif isinstance(value, list):
                    value = ", ".join(str(item) for item in value)
                custom_values.append({"label": definition.label, "value": value})
        context.update(
            activities=contact.activities.select_related("actor")[:50],
            tasks=scoped_tasks(
                contact.tasks.select_related("assignee"), request.user, request.membership
            )[:20],
            leads=scoped_leads(contact.leads.all(), request.user, request.membership)[:20],
            custom_values=custom_values,
            note_form=NoteForm(),
            can_edit=_can(request, "contacts.update"),
            can_delete=_can(request, "contacts.delete"),
            can_manage_tasks=_can(request, "tasks.manage"),
            can_manage_leads=_can(request, "leads.manage"),
        )
        return context


class ContactUpdateView(TenantPermissionRequiredMixin, UpdateView):
    permission_key = "contacts.update"
    template_name = "crm/contacts/form.html"
    form_class = ContactForm

    def get_object(self, queryset=None):
        return _scoped_contact(self.request, self.kwargs["public_id"])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(
            organization=self.request.organization,
            user=self.request.user,
            membership=self.request.membership,
            members=_assignable_users(self.request),
        )
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_edit"] = True
        return context

    def form_valid(self, form):
        try:
            update_contact(
                tenant=self.request.tenant,
                contact=self.object,
                actor=self.request.user,
                tags=form.cleaned_data["tags"],
                custom_fields=form.cleaned_custom_fields,
                **form.model_fields(),
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        messages.success(self.request, "Contacto actualizado.")
        return redirect("crm:contact_detail", public_id=self.object.public_id)


class ContactDeleteView(TenantPermissionRequiredMixin, View):
    permission_key = "contacts.delete"
    http_method_names = ["post"]

    def post(self, request, public_id):
        contact = _scoped_contact(request, public_id)
        delete_contact(tenant=request.tenant, contact=contact)
        messages.success(request, "Contacto eliminado.")
        return redirect("crm:contact_list")


class ContactAnonymizeView(TenantPermissionRequiredMixin, View):
    permission_key = "contacts.delete"
    http_method_names = ["post"]

    def post(self, request, public_id):
        contact = _scoped_contact(request, public_id)
        anonymize_contact(tenant=request.tenant, contact=contact, actor=request.user)
        messages.success(request, "Contacto anonimizado.")
        return redirect("crm:contact_detail", public_id=contact.public_id)


class ContactNoteView(TenantPermissionRequiredMixin, View):
    permission_key = "contacts.update"
    http_method_names = ["post"]

    def post(self, request, public_id):
        contact = _scoped_contact(request, public_id)
        form = NoteForm(request.POST)
        if form.is_valid():
            add_note(
                tenant=request.tenant,
                contact=contact,
                text=form.cleaned_data["text"],
                actor=request.user,
            )
            messages.success(request, "Nota adicionada.")
        else:
            messages.error(request, "A nota não pode estar vazia.")
        return redirect("crm:contact_detail", public_id=contact.public_id)


class ContactImportView(TenantPermissionRequiredMixin, View):
    permission_key = "contacts.import"
    template_name = "crm/contacts/import.html"

    def get(self, request):
        return render(request, self.template_name, {"form": ContactImportForm()})

    def post(self, request):
        form = ContactImportForm(request.POST, request.FILES)
        result = None
        if form.is_valid():
            try:
                result = import_contacts_csv(
                    tenant=request.tenant,
                    actor=request.user,
                    upload=form.cleaned_data["file"],
                    country=getattr(request.organization, "country", "AO"),
                )
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                if result.created:
                    messages.success(request, f"{result.created} contacto(s) importado(s).")
        return render(request, self.template_name, {"form": form, "result": result})


class ContactExportView(TenantPermissionRequiredMixin, View):
    permission_key = "contacts.export"

    def get(self, request):
        queryset = filter_contacts(_contacts_qs(request), request.GET)
        content = export_contacts_csv(queryset)
        response = HttpResponse(content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="contactos.csv"'
        return response


# --- Etiquetas ---


class TagListView(TenantPermissionRequiredMixin, View):
    permission_key = "contacts.view"
    template_name = "crm/tags/list.html"

    def get(self, request):
        return self._render(request, ContactTagForm())

    def post(self, request):
        if not _can(request, "contacts.update"):
            raise PermissionDenied
        form = ContactTagForm(request.POST)
        if form.is_valid():
            try:
                create_tag(
                    tenant=request.tenant,
                    name=form.cleaned_data["name"],
                    color=form.cleaned_data["color"],
                )
            except ValidationError as exc:
                form.add_error("name", " ".join(exc.messages))
            else:
                messages.success(request, "Etiqueta criada.")
                return redirect("crm:tag_list")
        return self._render(request, form)

    def _render(self, request, form):
        return render(
            request,
            self.template_name,
            {
                "tags": ContactTag.objects.annotate(
                    contact_count=Count(
                        "contact_links", filter=Q(contact_links__tenant=request.tenant)
                    )
                ).order_by("name"),
                "form": form,
                "can_manage": _can(request, "contacts.update"),
            },
        )


class TagDeleteView(TenantPermissionRequiredMixin, View):
    permission_key = "contacts.update"
    http_method_names = ["post"]

    def post(self, request, pk):
        tag = get_object_or_404(ContactTag, pk=pk)
        delete_tag(tenant=request.tenant, tag=tag)
        messages.success(request, "Etiqueta eliminada.")
        return redirect("crm:tag_list")


# --- Campos personalizados ---


class CustomFieldListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "custom_fields.manage"
    template_name = "crm/custom_fields/list.html"
    context_object_name = "fields"

    def get_queryset(self):
        return ContactField.objects.order_by("position", "id")


class CustomFieldCreateView(TenantPermissionRequiredMixin, CreateView):
    permission_key = "custom_fields.manage"
    template_name = "crm/custom_fields/form.html"
    form_class = ContactFieldForm

    def form_valid(self, form):
        create_contact_field(
            tenant=self.request.tenant,
            options=form.cleaned_options,
            **{name: form.cleaned_data[name] for name in form.Meta.fields},
        )
        messages.success(self.request, "Campo personalizado criado.")
        return redirect("crm:custom_field_list")


class CustomFieldUpdateView(TenantPermissionRequiredMixin, UpdateView):
    permission_key = "custom_fields.manage"
    template_name = "crm/custom_fields/form.html"
    form_class = ContactFieldForm

    def get_object(self, queryset=None):
        return get_object_or_404(ContactField, pk=self.kwargs["pk"])

    def form_valid(self, form):
        update_contact_field(
            tenant=self.request.tenant,
            contact_field=self.object,
            options=form.cleaned_options,
            **{name: form.cleaned_data[name] for name in form.Meta.fields},
        )
        messages.success(self.request, "Campo personalizado actualizado.")
        return redirect("crm:custom_field_list")


# --- Leads ---


def _leads_qs(request):
    qs = Lead.objects.select_related("contact", "owner")
    return scoped_leads(qs, request.user, request.membership)


def _scoped_lead(request, public_id):
    return get_object_or_404(_leads_qs(request), public_id=public_id)


def _lead_fields(form: LeadForm) -> dict:
    return {
        name: form.cleaned_data[name]
        for name in (
            "contact",
            "title",
            "origin",
            "interest_level",
            "priority",
            "status",
            "owner",
            "estimated_value",
            "lost_reason",
        )
    }


class LeadListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "leads.view"
    template_name = "crm/leads/list.html"
    context_object_name = "leads"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        queryset = _leads_qs(self.request).order_by("-created_at", "-id")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            queryset = queryset.filter(
                Q(title__icontains=q)
                | Q(origin__icontains=q)
                | Q(contact__first_name__icontains=q)
                | Q(contact__last_name__icontains=q)
            )
        status = self.request.GET.get("status")
        if status in Lead.Status.values:
            queryset = queryset.filter(status=status)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        context.update(
            filters=request.GET,
            query_string=_query_string(request),
            statuses=Lead.Status.choices,
            can_manage=_can(request, "leads.manage"),
        )
        return context


class LeadCreateView(TenantPermissionRequiredMixin, CreateView):
    permission_key = "leads.manage"
    template_name = "crm/leads/form.html"
    form_class = LeadForm

    def get_initial(self):
        initial = super().get_initial()
        contact_id = self.request.GET.get("contact")
        if contact_id and contact_id.isdigit():
            initial["contact"] = int(contact_id)
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(
            organization=self.request.organization,
            contacts=_contacts_qs(self.request),
            members=_assignable_users(self.request),
        )
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_edit"] = False
        return context

    def form_valid(self, form):
        lead = create_lead(
            tenant=self.request.tenant,
            actor=self.request.user,
            **_lead_fields(form),
        )
        messages.success(self.request, "Lead criado.")
        return redirect("crm:lead_update", public_id=lead.public_id)


class LeadUpdateView(TenantPermissionRequiredMixin, UpdateView):
    permission_key = "leads.manage"
    template_name = "crm/leads/form.html"
    form_class = LeadForm
    context_object_name = "lead"

    def get_object(self, queryset=None):
        return _scoped_lead(self.request, self.kwargs["public_id"])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(
            organization=self.request.organization,
            contacts=_contacts_qs(self.request),
            members=_assignable_users(self.request),
        )
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            is_edit=True,
            can_convert=self.object.status != Lead.Status.CONVERTED,
        )
        return context

    def form_valid(self, form):
        try:
            update_lead(
                tenant=self.request.tenant,
                lead=self.object,
                actor=self.request.user,
                **_lead_fields(form),
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        messages.success(self.request, "Lead actualizado.")
        return redirect("crm:lead_update", public_id=self.object.public_id)


class LeadConvertView(TenantPermissionRequiredMixin, View):
    permission_key = "leads.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        lead = _scoped_lead(request, public_id)
        convert_lead(tenant=request.tenant, lead=lead, actor=request.user)
        messages.success(request, "Lead convertido em cliente.")
        return redirect("crm:lead_update", public_id=lead.public_id)


# --- Tarefas ---


def _tasks_qs(request):
    qs = Task.objects.select_related("assignee", "contact")
    return scoped_tasks(qs, request.user, request.membership)


def _scoped_task(request, public_id):
    return get_object_or_404(_tasks_qs(request), public_id=public_id)


def _task_fields(form: TaskForm) -> dict:
    return {
        name: form.cleaned_data[name]
        for name in ("title", "description", "status", "priority", "assignee", "contact", "due_at")
    }


class TaskListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "tasks.view"
    template_name = "crm/tasks/list.html"
    context_object_name = "tasks"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        queryset = _tasks_qs(self.request)
        scope = self.request.GET.get("scope", "")
        if scope == "pending":
            queryset = queryset.filter(status__in=[Task.Status.PENDING, Task.Status.IN_PROGRESS])
        elif scope == "overdue":
            queryset = queryset.filter(
                status__in=[Task.Status.PENDING, Task.Status.IN_PROGRESS],
                due_at__lt=timezone.now(),
            )
        status = self.request.GET.get("status")
        if status in Task.Status.values:
            queryset = queryset.filter(status=status)
        return queryset.order_by("due_at", "-created_at", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        context.update(
            filters=request.GET,
            query_string=_query_string(request),
            scopes=(("", "Todas"), ("pending", "Pendentes"), ("overdue", "Atrasadas")),
            current_scope=request.GET.get("scope", ""),
            statuses=Task.Status.choices,
            can_manage=_can(request, "tasks.manage"),
        )
        return context


class TaskCreateView(TenantPermissionRequiredMixin, CreateView):
    permission_key = "tasks.manage"
    template_name = "crm/tasks/form.html"
    form_class = TaskForm

    def get_initial(self):
        initial = super().get_initial()
        contact_id = self.request.GET.get("contact")
        if contact_id and contact_id.isdigit():
            initial["contact"] = int(contact_id)
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(
            organization=self.request.organization,
            contacts=_contacts_qs(self.request),
            members=_assignable_users(self.request),
        )
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_edit"] = False
        return context

    def form_valid(self, form):
        create_task(
            tenant=self.request.tenant,
            actor=self.request.user,
            **_task_fields(form),
        )
        messages.success(self.request, "Tarefa criada.")
        return redirect("crm:task_list")


class TaskUpdateView(TenantPermissionRequiredMixin, UpdateView):
    permission_key = "tasks.manage"
    template_name = "crm/tasks/form.html"
    form_class = TaskForm
    context_object_name = "task"

    def get_object(self, queryset=None):
        return _scoped_task(self.request, self.kwargs["public_id"])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update(
            organization=self.request.organization,
            contacts=_contacts_qs(self.request),
            members=_assignable_users(self.request),
        )
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_edit"] = True
        return context

    def form_valid(self, form):
        try:
            update_task(
                tenant=self.request.tenant,
                task=self.object,
                actor=self.request.user,
                **_task_fields(form),
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        messages.success(self.request, "Tarefa actualizada.")
        return redirect("crm:task_list")


class TaskCompleteView(TenantPermissionRequiredMixin, View):
    permission_key = "tasks.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        task = _scoped_task(request, public_id)
        complete_task(tenant=request.tenant, task=task, actor=request.user)
        messages.success(request, "Tarefa concluída.")
        return redirect("crm:task_list")
