"""Serviços de CRM (camada 3 do isolamento — DATABASE_DESIGN.md §1.1).

Toda a operação recebe o `tenant` explícito e corre dentro do contexto desse tenant.
O âmbito do atendente (apenas os seus registos — PERMISSIONS_MATRIX.md §4) é aplicado
aqui, na camada de serviço, e não apenas na interface.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.notifications.services import notify
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch

from .custom_fields import active_fields, clean_values
from .models import Activity, Contact, ContactField, ContactTag, ContactTagLink, Lead, Task

PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")
COUNTRY_CODES = {
    "AO": "244",
    "PT": "351",
    "MZ": "258",
    "CV": "238",
    "BR": "55",
    "ZA": "27",
    "NA": "264",
}
MAX_IMPORT_ROWS = 5000

CONTACT_FIELDS = (
    "first_name",
    "last_name",
    "phone",
    "email",
    "company",
    "source",
    "category",
    "status",
    "owner",
)
LEAD_FIELDS = (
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
TASK_FIELDS = (
    "title",
    "description",
    "status",
    "priority",
    "assignee",
    "contact",
    "due_at",
)

CONTACT_LABELS = {
    "first_name": "Nome",
    "last_name": "Apelido",
    "phone": "Telefone",
    "email": "Email",
    "company": "Empresa",
    "source": "Origem",
    "category": "Categoria",
    "status": "Estado",
    "owner": "Responsável",
}
LEAD_LABELS = {
    "title": "Título",
    "origin": "Origem",
    "interest_level": "Interesse",
    "priority": "Prioridade",
    "status": "Estado",
    "owner": "Responsável",
    "estimated_value": "Valor estimado",
    "lost_reason": "Motivo de perda",
    "contact": "Contacto",
}


# --- Telefone (E.164 — PRD 3.1) ---


def normalize_phone(raw, *, country: str = "AO") -> str:
    """Normaliza para E.164. Vazio fica vazio; inválido levanta `ValidationError`."""
    if raw is None:
        return ""
    value = re.sub(r"[\s\-().]", "", str(raw))
    if not value:
        return ""
    if value.startswith("00"):
        value = "+" + value[2:]
    elif not value.startswith("+"):
        code = COUNTRY_CODES.get((country or "AO").upper())
        if code is None:
            raise ValidationError(
                "Indica o telefone com o indicativo internacional (ex.: +244923456789)."
            )
        value = f"+{code}{value.lstrip('0')}"
    if not PHONE_RE.match(value):
        raise ValidationError("Telefone inválido. Usa o formato internacional, ex.: +244923456789.")
    return value


def _check_phone_available(phone: str, *, exclude_pk=None) -> None:
    if not phone:
        return
    qs = Contact.objects.filter(phone=phone)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise ValidationError("Já existe um contacto com este telefone na organização.")


# --- Âmbito por papel (PERMISSIONS_MATRIX.md §4) ---


def _is_agent(user, membership) -> bool:
    if getattr(user, "is_platform_admin", False):
        return False
    if membership is None or membership.role is None:
        return False
    return membership.role.key == "agent"


def scoped_contacts(queryset, user, membership):
    """Atendente só vê contactos que lhe estão atribuídos."""
    if _is_agent(user, membership):
        return queryset.filter(owner=user)
    return queryset


def scoped_leads(queryset, user, membership):
    if _is_agent(user, membership):
        return queryset.filter(owner=user)
    return queryset


def scoped_tasks(queryset, user, membership):
    if _is_agent(user, membership):
        return queryset.filter(Q(assignee=user) | Q(created_by=user))
    return queryset


def _assert_tenant(tenant, obj, label: str = "O registo") -> None:
    if obj.tenant_id != tenant.pk:
        raise TenantMismatch(f"{label} não pertence ao tenant indicado.")


def _assert_fields(fields: dict, allowed: tuple[str, ...]) -> None:
    unknown = set(fields) - set(allowed)
    if unknown:
        raise TypeError(f"Campos não suportados: {', '.join(sorted(unknown))}.")


# --- Histórico (PRD 3.5) ---


def log_activity(
    *,
    tenant,
    contact: Contact,
    type: str,
    description: str,
    actor=None,
    metadata: dict | None = None,
    occurred_at=None,
) -> Activity:
    _assert_tenant(tenant, contact, "O contacto")
    return Activity.objects.create(
        tenant=tenant,
        contact=contact,
        type=type,
        description=description,
        actor=actor,
        metadata=metadata or {},
        occurred_at=occurred_at or timezone.now(),
    )


def _touch_contact(contact: Contact) -> None:
    contact.last_interaction_at = timezone.now()
    contact.save(update_fields=["last_interaction_at", "updated_at"])


# --- Contactos ---


@transaction.atomic
def create_contact(*, tenant, actor=None, tags=(), custom_fields=None, **fields) -> Contact:
    _assert_fields(fields, CONTACT_FIELDS)
    with tenant_context(tenant):
        from apps.billing.services import enforce_limit_if_subscribed

        enforce_limit_if_subscribed(
            tenant=tenant,
            limit_key="contacts",
            current_count=Contact.objects.filter(tenant=tenant).count(),
        )
        payload = dict(fields)
        payload["phone"] = normalize_phone(payload.get("phone", ""))
        _check_phone_available(payload["phone"])
        if payload.get("owner") is None:
            payload["owner"] = actor
        if not payload.get("source"):
            payload["source"] = Contact.Source.MANUAL

        fields_definition = active_fields()
        values, errors = clean_values(fields_definition, custom_fields or {})
        if errors:
            raise ValidationError(list(errors.values()))

        contact = Contact.objects.create(
            tenant=tenant,
            custom_fields=values,
            last_interaction_at=timezone.now(),
            **payload,
        )
        _set_tags(tenant=tenant, contact=contact, tags=tags)
        log_activity(
            tenant=tenant,
            contact=contact,
            type=Activity.Type.EDIT,
            description="Contacto criado.",
            actor=actor,
        )
        from apps.automation import hooks as automation_hooks

        automation_hooks.contact_created(contact)
        return contact


@transaction.atomic
def update_contact(
    *, tenant, contact: Contact, actor=None, tags=None, custom_fields=None, **fields
) -> Contact:
    _assert_fields(fields, CONTACT_FIELDS)
    _assert_tenant(tenant, contact)
    with tenant_context(tenant):
        # O formulário pode já ter alterado a instância em memória: ler o estado guardado.
        contact = Contact.objects.get(pk=contact.pk)
        old_status = contact.status
        changes: dict[str, dict[str, str]] = {}
        changed_fields: list[str] = []

        if "phone" in fields:
            fields["phone"] = normalize_phone(fields["phone"])
            _check_phone_available(fields["phone"], exclude_pk=contact.pk)

        for name, value in fields.items():
            old = getattr(contact, name)
            if name == "owner":
                old_value, new_value = old.pk if old else None, value.pk if value else None
                old_label = str(old) if old else ""
                new_label = str(value) if value else ""
                changed = old_value != new_value
            else:
                old_label, new_label = str(old or ""), str(value or "")
                changed = old != value
            if changed:
                changes[name] = {"from": old_label, "to": new_label}
                changed_fields.append(name)
                setattr(contact, name, value)

        if custom_fields is not None:
            fields_definition = active_fields()
            values, errors = clean_values(
                fields_definition, custom_fields, base=contact.custom_fields or {}
            )
            if errors:
                raise ValidationError(list(errors.values()))
            if values != (contact.custom_fields or {}):
                changes["custom_fields"] = {"from": "", "to": ""}
                contact.custom_fields = values
                changed_fields.append("custom_fields")

        tag_names = None
        if tags is not None:
            current = sorted(contact.tags.values_list("name", flat=True))
            wanted = sorted(tag.name for tag in tags)
            if current != wanted:
                tag_names = (current, wanted)
                _set_tags(tenant=tenant, contact=contact, tags=tags)

        if changed_fields:
            contact.save(update_fields=[*changed_fields, "updated_at"])
        elif tag_names is not None:
            contact.save(update_fields=["updated_at"])

        if changes:
            labels = [CONTACT_LABELS.get(name, "Campos personalizados") for name in changes]
            log_activity(
                tenant=tenant,
                contact=contact,
                type=Activity.Type.EDIT,
                description=f"Contacto actualizado: {', '.join(labels)}.",
                actor=actor,
                metadata={"changes": changes},
            )
        if tag_names is not None:
            before, after = tag_names
            log_activity(
                tenant=tenant,
                contact=contact,
                type=Activity.Type.EDIT,
                description=(
                    f"Etiquetas actualizadas: {'; '.join(after) if after else 'nenhuma'}."
                ),
                actor=actor,
                metadata={"tags": {"from": before, "to": after}},
            )
        if changes or tag_names is not None:
            _touch_contact(contact)
        if contact.status != old_status:
            from apps.automation import hooks as automation_hooks

            automation_hooks.entity_status_changed(
                tenant=tenant,
                entity_type="contact",
                entity=contact,
                from_status=old_status,
                to_status=contact.status,
            )
        return contact


def delete_contact(*, tenant, contact: Contact) -> None:
    _assert_tenant(tenant, contact)
    with tenant_context(tenant):
        contact.delete()


@transaction.atomic
def anonymize_contact(*, tenant, contact: Contact, actor=None) -> Contact:
    """Remove os dados identificativos mantendo o histórico (PRD Módulo 01 / 11)."""
    _assert_tenant(tenant, contact)
    with tenant_context(tenant):
        contact = Contact.objects.get(pk=contact.pk)
        contact.first_name = "Contacto"
        contact.last_name = ""
        contact.phone = ""
        contact.email = ""
        contact.company = ""
        contact.category = ""
        contact.custom_fields = {}
        contact.status = Contact.Status.ARCHIVED
        contact.is_active = False
        contact.anonymized_at = timezone.now()
        contact.save()
        ContactTagLink.objects.filter(contact=contact).delete()
        log_activity(
            tenant=tenant,
            contact=contact,
            type=Activity.Type.EDIT,
            description="Contacto anonimizado.",
            actor=actor,
        )
        return contact


def _set_tags(*, tenant, contact: Contact, tags) -> None:
    ContactTagLink.objects.filter(contact=contact).delete()
    for tag in tags:
        _assert_tenant(tenant, tag, "A etiqueta")
        ContactTagLink.objects.create(tenant=tenant, contact=contact, tag=tag)


@transaction.atomic
def create_tag(*, tenant, name: str, color: str = "#174d43") -> ContactTag:
    name = name.strip()
    if not name:
        raise ValidationError("Indica o nome da etiqueta.")
    with tenant_context(tenant):
        if ContactTag.objects.filter(name__iexact=name).exists():
            raise ValidationError("Já existe uma etiqueta com este nome.")
        return ContactTag.objects.create(tenant=tenant, name=name, color=color)


def delete_tag(*, tenant, tag: ContactTag) -> None:
    _assert_tenant(tenant, tag, "A etiqueta")
    with tenant_context(tenant):
        tag.delete()


@transaction.atomic
def create_contact_field(*, tenant, **fields) -> ContactField:
    with tenant_context(tenant):
        return ContactField.objects.create(tenant=tenant, **fields)


def update_contact_field(*, tenant, contact_field: ContactField, **fields) -> ContactField:
    _assert_tenant(tenant, contact_field, "O campo personalizado")
    with tenant_context(tenant):
        contact_field = ContactField.objects.get(pk=contact_field.pk)
        for name, value in fields.items():
            setattr(contact_field, name, value)
        contact_field.save()
        return contact_field


# --- Importação / exportação CSV ---


@dataclass
class ImportResult:
    created: int = 0
    skipped: int = 0
    errors: list[dict] = field(default_factory=list)


IMPORT_COLUMNS = (
    "first_name",
    "last_name",
    "phone",
    "email",
    "company",
    "source",
    "category",
    "status",
    "tags",
)


def import_contacts_csv(*, tenant, actor=None, upload, country: str = "AO") -> ImportResult:
    """Importa contactos de um CSV (UTF-8). Deduplica por telefone e valida linha a linha.

    Colunas aceites: `first_name` (obrigatória), `last_name`, `phone`, `email`, `company`,
    `source`, `category`, `status`, `tags` (separadas por `;`). Linhas inválidas são
    reportadas com o número de linha e não impedem as restantes.
    """
    content = upload.read() if hasattr(upload, "read") else upload
    if isinstance(content, str):
        content = content.encode("utf-8")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError("O ficheiro tem de estar em UTF-8.") from None

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValidationError("O ficheiro CSV está vazio.")
    headers = [(name or "").strip().lower() for name in reader.fieldnames]
    unknown = [name for name in headers if name not in IMPORT_COLUMNS]
    if unknown:
        raise ValidationError(f"Colunas desconhecidas no CSV: {', '.join(unknown)}.")
    if "first_name" not in headers:
        raise ValidationError("O CSV tem de incluir a coluna first_name.")

    rows = []
    for raw_row in reader:
        normalised = {
            (key or "").strip().lower(): (value or "").strip()
            for key, value in raw_row.items()
            if key is not None
        }
        if any(normalised.values()):
            rows.append(normalised)
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValidationError(
            f"O ficheiro tem {len(rows)} linhas; o máximo por importação é {MAX_IMPORT_ROWS}."
        )

    result = ImportResult()
    with tenant_context(tenant):
        existing_phones = set(Contact.objects.exclude(phone="").values_list("phone", flat=True))
        tags_by_name = {tag.name.lower(): tag for tag in ContactTag.objects.all()}
        activities: list[Activity] = []

        with transaction.atomic():
            for line, row in enumerate(rows, start=2):
                try:
                    phone = normalize_phone(row.get("phone", ""), country=country)
                except ValidationError as exc:
                    result.errors.append({"line": line, "message": " ".join(exc.messages)})
                    continue

                if phone and phone in existing_phones:
                    result.skipped += 1
                    continue

                message = _validate_import_row(row)
                if message:
                    result.errors.append({"line": line, "message": message})
                    continue

                source = row.get("source", "").lower() or Contact.Source.IMPORT
                status = row.get("status", "").lower() or Contact.Status.LEAD
                contact = Contact.objects.create(
                    tenant=tenant,
                    first_name=row["first_name"][:80],
                    last_name=row.get("last_name", "")[:80],
                    phone=phone,
                    email=row.get("email", ""),
                    company=row.get("company", "")[:150],
                    source=source,
                    category=row.get("category", "")[:40],
                    status=status,
                    custom_fields={},
                )
                if phone:
                    existing_phones.add(phone)

                names = [part.strip() for part in row.get("tags", "").split(";") if part.strip()]
                for name in names:
                    tag = tags_by_name.get(name.lower())
                    if tag is None:
                        tag = ContactTag.objects.create(
                            tenant=tenant, name=name[:40], color="#174d43"
                        )
                        tags_by_name[tag.name.lower()] = tag
                    ContactTagLink.objects.create(tenant=tenant, contact=contact, tag=tag)

                result.created += 1
                activities.append(
                    Activity(
                        tenant=tenant,
                        contact=contact,
                        type=Activity.Type.EDIT,
                        description="Contacto importado.",
                        actor=actor,
                        metadata={"source": "csv"},
                        occurred_at=timezone.now(),
                    )
                )

            Activity.objects.bulk_create(activities)

    return result


def _validate_import_row(row: dict) -> str | None:
    if not row.get("first_name"):
        return "O campo first_name é obrigatório."
    email = row.get("email", "")
    if email:
        try:
            validate_email(email)
        except ValidationError:
            return "Email inválido."
    source = row.get("source", "").lower()
    if source and source not in Contact.Source.values:
        return f"Origem inválida: {source}."
    status = row.get("status", "").lower()
    if status and status not in Contact.Status.values:
        return f"Estado inválido: {status}."
    return None


def export_contacts_csv(contacts) -> str:
    """CSV (UTF-8 com BOM para Excel) dos contactos indicados.

    As colunas são as mesmas aceites pela importação, para permitir reimportar sem editar.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(list(IMPORT_COLUMNS))
    for contact in contacts.prefetch_related("tags"):
        writer.writerow(
            [
                contact.first_name,
                contact.last_name,
                contact.phone,
                contact.email,
                contact.company,
                contact.source,
                contact.category,
                contact.status,
                ";".join(sorted(tag.name for tag in contact.tags.all())),
            ]
        )
    return "\ufeff" + buffer.getvalue()


# --- Leads (PRD 3.2) ---


@transaction.atomic
def create_lead(*, tenant, actor=None, **fields) -> Lead:
    _assert_fields(fields, LEAD_FIELDS)
    with tenant_context(tenant):
        payload = dict(fields)
        if payload.get("owner") is None:
            payload["owner"] = actor
        contact = payload.get("contact")
        if contact is not None:
            _assert_tenant(tenant, contact, "O contacto")
        lead = Lead.objects.create(tenant=tenant, **payload)
        if contact is not None:
            log_activity(
                tenant=tenant,
                contact=contact,
                type=Activity.Type.EDIT,
                description=f"Lead criado: {lead.title}.",
                actor=actor,
            )
        from apps.automation import hooks as automation_hooks

        automation_hooks.lead_created(lead)
        return lead


@transaction.atomic
def update_lead(*, tenant, lead: Lead, actor=None, **fields) -> Lead:
    _assert_fields(fields, LEAD_FIELDS)
    _assert_tenant(tenant, lead, "O lead")
    with tenant_context(tenant):
        lead = Lead.objects.get(pk=lead.pk)
        new_contact = fields.get("contact", lead.contact)
        if new_contact is not None:
            _assert_tenant(tenant, new_contact, "O contacto")

        old_status = lead.status
        new_status = fields.get("status", old_status)
        if (
            new_status == Lead.Status.LOST
            and not (fields.get("lost_reason", lead.lost_reason) or "").strip()
        ):
            raise ValidationError("Indica o motivo de perda.")

        changes = []
        for name, value in fields.items():
            old = getattr(lead, name)
            if name in ("contact", "owner"):
                changed = (old.pk if old else None) != (value.pk if value else None)
            else:
                changed = old != value
            if changed:
                setattr(lead, name, value)
                changes.append(LEAD_LABELS.get(name, name))

        if new_status != old_status:
            if new_status == Lead.Status.CONVERTED:
                lead.converted_at = timezone.now()
                if lead.contact is not None:
                    lead.contact.status = Contact.Status.CUSTOMER
                    lead.contact.is_active = True
                    lead.contact.save(update_fields=["status", "is_active", "updated_at"])
            else:
                lead.converted_at = None
            lead.status = new_status

        lead.save()
        target = lead.contact
        if new_status != old_status and target is not None:
            old_label = Lead.Status(old_status).label
            new_label = Lead.Status(new_status).label
            log_activity(
                tenant=tenant,
                contact=target,
                type=Activity.Type.STAGE_CHANGE,
                description=f"Lead «{lead.title}»: {old_label} → {new_label}.",
                actor=actor,
                metadata={"lead": str(lead.public_id), "from": old_status, "to": new_status},
            )
            if new_status == Lead.Status.CONVERTED:
                _touch_contact(target)
        elif changes and target is not None:
            log_activity(
                tenant=tenant,
                contact=target,
                type=Activity.Type.EDIT,
                description=f"Lead «{lead.title}» actualizado: {', '.join(changes)}.",
                actor=actor,
            )
        if new_status != old_status:
            from apps.automation import hooks as automation_hooks

            automation_hooks.entity_status_changed(
                tenant=tenant,
                entity_type="lead",
                entity=lead,
                from_status=old_status,
                to_status=new_status,
            )
        return lead


def convert_lead(*, tenant, lead: Lead, actor=None) -> Lead:
    """Converte o lead em cliente e actualiza o contacto associado."""
    return update_lead(tenant=tenant, lead=lead, actor=actor, status=Lead.Status.CONVERTED)


# --- Tarefas (PRD 3.4) ---


@transaction.atomic
def create_task(*, tenant, actor=None, **fields) -> Task:
    _assert_fields(fields, TASK_FIELDS)
    with tenant_context(tenant):
        payload = dict(fields)
        contact = payload.get("contact")
        if contact is not None:
            _assert_tenant(tenant, contact, "O contacto")
        assignee = payload.get("assignee")
        if assignee is not None:
            _check_assignee(tenant, assignee)
        task = Task.objects.create(tenant=tenant, created_by=actor, **payload)
        if task.status == Task.Status.DONE and task.completed_at is None:
            task.completed_at = timezone.now()
            task.save(update_fields=["completed_at", "updated_at"])
        if contact is not None:
            log_activity(
                tenant=tenant,
                contact=contact,
                type=Activity.Type.TASK,
                description=f"Tarefa criada: {task.title}.",
                actor=actor,
            )
        _notify_assignee(tenant=tenant, task=task, actor=actor)
        return task


@transaction.atomic
def update_task(*, tenant, task: Task, actor=None, **fields) -> Task:
    _assert_fields(fields, TASK_FIELDS)
    _assert_tenant(tenant, task, "A tarefa")
    with tenant_context(tenant):
        task = Task.objects.get(pk=task.pk)
        new_contact = fields.get("contact", task.contact)
        if new_contact is not None:
            _assert_tenant(tenant, new_contact, "O contacto")
        old_assignee = task.assignee
        old_status = task.status
        if "assignee" in fields and fields["assignee"] is not None:
            _check_assignee(tenant, fields["assignee"])

        for name, value in fields.items():
            setattr(task, name, value)

        if task.status != old_status:
            if task.status == Task.Status.DONE:
                task.completed_at = timezone.now()
                if task.contact is not None:
                    log_activity(
                        tenant=tenant,
                        contact=task.contact,
                        type=Activity.Type.TASK,
                        description=f"Tarefa concluída: {task.title}.",
                        actor=actor,
                    )
                    _touch_contact(task.contact)
            else:
                task.completed_at = None
        task.save()

        if task.assignee_id != (old_assignee.pk if old_assignee else None):
            _notify_assignee(tenant=tenant, task=task, actor=actor)
        if task.status != old_status:
            from apps.automation import hooks as automation_hooks

            automation_hooks.entity_status_changed(
                tenant=tenant,
                entity_type="task",
                entity=task,
                from_status=old_status,
                to_status=task.status,
            )
        return task


def complete_task(*, tenant, task: Task, actor=None) -> Task:
    return update_task(tenant=tenant, task=task, actor=actor, status=Task.Status.DONE)


def _check_assignee(tenant, user) -> None:
    from apps.organizations.models import Membership

    belongs = Membership.objects.filter(
        organization__tenant=tenant,
        user=user,
        status=Membership.Status.ACTIVE,
    ).exists()
    if not belongs:
        raise ValidationError("O responsável tem de ser um membro activo da organização.")


def _notify_assignee(*, tenant, task: Task, actor) -> None:
    assignee = task.assignee
    if assignee is None or (actor is not None and assignee.pk == actor.pk):
        return
    if task.contact is not None:
        link = reverse("crm:contact_detail", args=[task.contact.public_id])
    else:
        link = reverse("crm:task_list")
    body = (task.description or "").strip()
    notify(
        tenant=tenant,
        user=assignee,
        type="task.assigned",
        title=f"Nova tarefa: {task.title}",
        body=body[:200],
        link=link,
    )


# --- Notas ---


def add_note(*, tenant, contact: Contact, text: str, actor=None) -> Activity:
    """Nota interna na linha temporal do contacto."""
    text = text.strip()
    if not text:
        raise ValidationError("A nota não pode estar vazia.")
    with tenant_context(tenant):
        activity = log_activity(
            tenant=tenant,
            contact=contact,
            type=Activity.Type.NOTE,
            description=text,
            actor=actor,
        )
        _touch_contact(contact)
        return activity


def filter_contacts(queryset, params):
    """Aplica pesquisa e filtros da listagem de contactos (PRD Sprint 04)."""
    q = (params.get("q") or "").strip()
    if q:
        queryset = queryset.filter(
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(phone__icontains=q)
            | Q(email__icontains=q)
            | Q(company__icontains=q)
        )
    status = params.get("status")
    if status in Contact.Status.values:
        queryset = queryset.filter(status=status)
    owner = params.get("owner")
    if owner:
        try:
            queryset = queryset.filter(owner_id=int(owner))
        except (TypeError, ValueError):
            pass
    tag = params.get("tag")
    if tag:
        try:
            queryset = queryset.filter(tags__id=int(tag)).distinct()
        except (TypeError, ValueError):
            pass
    return queryset


def parse_decimal(value) -> Decimal | None:
    """Converte valores do formulário para `Decimal` (vazio → `None`)."""
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ValidationError("Indica um valor numérico válido.") from None
