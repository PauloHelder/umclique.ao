"""Sprint 04 — CRM: contactos, pesquisa/filtros, etiquetas, campos personalizados, CSV, leads, tarefas."""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.crm.models import Activity, Contact, ContactField, ContactTag, Lead, Task
from apps.crm.services import (
    add_note,
    anonymize_contact,
    convert_lead,
    create_contact,
    create_lead,
    create_tag,
    create_task,
    scoped_contacts,
    update_contact,
    update_lead,
)
from apps.notifications.models import Notification
from apps.organizations.models import Membership
from apps.tenants.context import tenant_context
from apps.tenants.exceptions import TenantMismatch
from tests.factories import add_user_to, make_user, open_session

pytestmark = pytest.mark.django_db

CONTACTS = reverse("crm:contact_list")
CONTACTS_NEW = reverse("crm:contact_create")
IMPORT = reverse("crm:contact_import")
EXPORT = reverse("crm:contact_export")
TAGS = reverse("crm:tag_list")
FIELDS = reverse("crm:custom_field_list")
FIELDS_NEW = reverse("crm:custom_field_create")
LEADS = reverse("crm:lead_list")
LEADS_NEW = reverse("crm:lead_create")
TASKS = reverse("crm:task_list")
TASKS_NEW = reverse("crm:task_create")


def make_contact(workspace, **overrides) -> Contact:
    data = {
        "first_name": "Ana",
        "last_name": "Silva",
        "phone": "+244923456789",
        "email": "ana@example.com",
    }
    data.update(overrides)
    actor = data.pop("actor", workspace.owner)
    return create_contact(tenant=workspace.tenant, actor=actor, **data)


def unique_phone(n: int) -> str:
    return f"+24492{n:07d}"


def contact_payload(**overrides) -> dict:
    data = {
        "first_name": "Carlos",
        "last_name": "Mendes",
        "phone": "924111222",
        "email": "carlos@example.com",
        "company": "",
        "source": "manual",
        "category": "",
        "status": "lead",
        "owner": "",
        "tags": [],
    }
    data.update(overrides)
    return data


# --- Modelos e serviços: contactos, isolamento, histórico ---


def test_criar_contacto_normaliza_telefone_e_aceita_responsavel_por_omissao(workspace):
    contact = make_contact(workspace, phone="923 456 789")

    assert contact.phone == "+244923456789"
    assert contact.owner == workspace.owner
    assert contact.source == Contact.Source.MANUAL
    activity = Activity.objects.unscoped().get(contact=contact)
    assert activity.type == Activity.Type.EDIT
    assert "Contacto criado" in activity.description
    assert activity.actor == workspace.owner


def test_telefone_duplicado_na_organizacao_e_recusado(workspace):
    make_contact(workspace, phone="+244923456789")

    with pytest.raises(ValidationError, match="Já existe um contacto com este telefone"):
        make_contact(workspace, first_name="Outro", phone="923456789")


def test_contacto_fica_isolado_por_tenant(workspace, other_workspace):
    contact = make_contact(workspace)

    assert Contact.objects.unscoped().count() == 1
    with tenant_context(other_workspace.tenant):
        assert Contact.objects.count() == 0
        with pytest.raises(Contact.DoesNotExist):
            Contact.objects.get(pk=contact.pk)

    with pytest.raises(TenantMismatch):
        update_contact(tenant=other_workspace.tenant, contact=contact, actor=other_workspace.owner)


def test_actualizar_contacto_regista_alteracoes_no_historico(workspace):
    contact = make_contact(workspace)

    update_contact(
        tenant=workspace.tenant,
        contact=contact,
        actor=workspace.owner,
        first_name="Ana Maria",
        phone="924000111",
    )

    contact.refresh_from_db()
    assert contact.first_name == "Ana Maria"
    assert contact.phone == "+244924000111"
    activity = Activity.objects.unscoped().filter(contact=contact).latest("id")
    assert "Nome" in activity.description
    assert activity.metadata["changes"]["first_name"] == {
        "from": "Ana",
        "to": "Ana Maria",
    }


def test_actualizar_contacto_com_telefone_de_outro_contacto_e_recusado(workspace):
    make_contact(workspace, phone="+244923456789")
    outro = make_contact(workspace, first_name="Bruno", phone="+244923000111")

    with pytest.raises(ValidationError):
        update_contact(
            tenant=workspace.tenant, contact=outro, actor=workspace.owner, phone="923456789"
        )


def test_anonimizar_remove_dados_identificativos_e_mantem_historico(workspace):
    contact = make_contact(workspace, tags=[create_tag(tenant=workspace.tenant, name="VIP")])
    antes = Activity.objects.unscoped().filter(contact=contact).count()

    anonymize_contact(tenant=workspace.tenant, contact=contact, actor=workspace.owner)

    contact.refresh_from_db()
    assert contact.first_name == "Contacto"
    assert contact.last_name == ""
    assert contact.phone == ""
    assert contact.email == ""
    assert contact.custom_fields == {}
    assert contact.status == Contact.Status.ARCHIVED
    assert contact.anonymized_at is not None
    assert contact.is_anonymized is True
    with tenant_context(workspace.tenant):
        assert contact.tags.count() == 0
    assert Activity.objects.unscoped().filter(contact=contact).count() == antes + 1


# --- Permissões ---


def test_owner_ve_a_listagem_e_o_detalhe_do_contacto(client, workspace):
    contact = make_contact(workspace)
    open_session(client, workspace.owner, workspace)

    assert client.get(CONTACTS).status_code == 200
    resposta = client.get(reverse("crm:contact_detail", args=[contact.public_id]))

    assert resposta.status_code == 200
    assert contact.full_name in resposta.content.decode()


def test_analista_ve_mas_nao_cria_edita_nem_elimina_contactos(client, workspace):
    contact = make_contact(workspace)
    analista = add_user_to(workspace, "analista@example.com", "analyst").user
    open_session(client, analista, workspace)

    assert client.get(CONTACTS).status_code == 200
    assert client.get(EXPORT).status_code == 200
    assert client.get(CONTACTS_NEW).status_code == 403
    assert client.post(CONTACTS_NEW, contact_payload()).status_code == 403
    assert client.get(reverse("crm:contact_update", args=[contact.public_id])).status_code == 403
    assert client.post(reverse("crm:contact_delete", args=[contact.public_id])).status_code == 403


def test_agente_so_ve_os_contactos_que_lhe_estao_atribuidos(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    do_owner = make_contact(workspace, first_name="Do Owner", phone="+244923000111")
    do_agente = make_contact(
        workspace,
        first_name="Do Agente",
        phone="+244923000222",
        owner=agente,
        actor=agente,
    )
    open_session(client, agente, workspace)

    resposta = client.get(CONTACTS)
    ids = [contact.pk for contact in resposta.context["contacts"]]
    assert ids == [do_agente.pk]

    assert client.get(reverse("crm:contact_detail", args=[do_agente.public_id])).status_code == 200
    assert client.get(reverse("crm:contact_detail", args=[do_owner.public_id])).status_code == 404
    assert client.get(reverse("crm:contact_update", args=[do_owner.public_id])).status_code == 404


def test_agente_cria_contacto_que_fica_atribuido_a_ele_proprio(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    resposta = client.post(CONTACTS_NEW, contact_payload(owner=""))

    assert resposta.status_code == 302
    contact = Contact.objects.unscoped().get(phone="+244924111222")
    assert contact.owner == agente


def test_contactos_de_outra_organizacao_nao_aparecem_nem_abrem(client, workspace, other_workspace):
    alheio = make_contact(other_workspace, phone="+244923000333")
    make_contact(workspace)
    open_session(client, workspace.owner, workspace)

    resposta = client.get(CONTACTS)
    assert [c.pk for c in resposta.context["contacts"]] != [alheio.pk]
    assert client.get(reverse("crm:contact_detail", args=[alheio.public_id])).status_code == 404
    assert client.get(reverse("crm:contact_export")).content.count(b"923000333") == 0


# --- CRUD web, pesquisa e filtros ---


def test_criar_contacto_pela_web(client, workspace):
    open_session(client, workspace.owner, workspace)

    resposta = client.post(CONTACTS_NEW, contact_payload())

    contact = Contact.objects.unscoped().get(phone="+244924111222")
    assert resposta.status_code == 302
    assert resposta.url == reverse("crm:contact_detail", args=[contact.public_id])
    assert contact.first_name == "Carlos"
    assert (
        Activity.objects.unscoped().filter(contact=contact, description="Contacto criado.").exists()
    )


def test_formulario_de_contacto_mostra_erros_de_validacao(client, workspace):
    open_session(client, workspace.owner, workspace)

    resposta = client.post(CONTACTS_NEW, contact_payload(first_name="", phone="123"))

    assert resposta.status_code == 200
    conteudo = resposta.content.decode()
    assert "formato internacional" in conteudo
    assert "obrigatório" in conteudo
    assert Contact.objects.unscoped().count() == 0


def test_editar_e_eliminar_contacto_pela_web(client, workspace):
    contact = make_contact(workspace)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        reverse("crm:contact_update", args=[contact.public_id]),
        contact_payload(
            first_name="Ana",
            last_name="Silva",
            phone="+244923456789",
            email="novo@example.com",
            owner=workspace.owner.pk,
        ),
    )
    assert resposta.status_code == 302
    contact.refresh_from_db()
    assert contact.email == "novo@example.com"

    resposta = client.post(reverse("crm:contact_delete", args=[contact.public_id]))
    assert resposta.status_code == 302
    assert resposta.url == CONTACTS
    assert not Contact.objects.unscoped().filter(pk=contact.pk).exists()


def test_pesquisa_e_filtros_de_contactos(client, workspace):
    tag = create_tag(tenant=workspace.tenant, name="VIP")
    ana = make_contact(workspace, first_name="Ana", status="customer", tags=[tag])
    bruno = make_contact(
        workspace,
        first_name="Bruno",
        phone="+244923000222",
        email="bruno@example.com",
        status="lead",
    )
    open_session(client, workspace.owner, workspace)

    def ids(**params):
        return [c.pk for c in client.get(CONTACTS, params).context["contacts"]]

    assert ids(q="ana") == [ana.pk]
    assert ids(q="923000222") == [bruno.pk]
    assert ids(status="customer") == [ana.pk]
    assert ids(tag=str(tag.pk)) == [ana.pk]
    assert set(ids(owner=str(workspace.owner.pk))) == {ana.pk, bruno.pk}
    assert ids(q="inexistente") == []
    # Parâmetros inválidos não rebentam.
    assert client.get(CONTACTS, {"owner": "abc", "tag": "x"}).status_code == 200


def test_listagem_pagina_a_25_contactos(client, workspace):
    for i in range(30):
        make_contact(workspace, first_name=f"Contacto {i}", phone=unique_phone(i))
    open_session(client, workspace.owner, workspace)

    primeira = client.get(CONTACTS)
    segunda = client.get(CONTACTS, {"page": 2})

    assert len(primeira.context["contacts"]) == 25
    assert primeira.context["page_obj"].paginator.num_pages == 2
    assert len(segunda.context["contacts"]) == 5
    assert "page=2" in primeira.content.decode()


# --- Etiquetas ---


def test_gerir_etiquetas(client, workspace):
    open_session(client, workspace.owner, workspace)

    assert client.get(TAGS).status_code == 200
    resposta = client.post(TAGS, {"name": "VIP", "color": "#dc5555"})
    assert resposta.status_code == 302
    tag = ContactTag.objects.unscoped().get(name="VIP")
    assert tag.color == "#dc5555"

    resposta = client.post(TAGS, {"name": "vip", "color": "#dc5555"})
    assert resposta.status_code == 200
    assert "Já existe uma etiqueta" in resposta.content.decode()

    resposta = client.post(TAGS, {"name": "Cor Má", "color": "#zzzzzz"})
    assert resposta.status_code == 200
    assert "hexadecimal" in resposta.content.decode()

    contact = make_contact(workspace, tags=[tag])
    resposta = client.post(reverse("crm:tag_delete", args=[tag.pk]))
    assert resposta.status_code == 302
    assert not ContactTag.objects.unscoped().filter(pk=tag.pk).exists()
    contact.refresh_from_db()
    with tenant_context(workspace.tenant):
        assert contact.tags.count() == 0
    assert Contact.objects.unscoped().filter(pk=contact.pk).exists()


def test_analista_nao_gera_etiquetas(client, workspace):
    analista = add_user_to(workspace, "analista@example.com", "analyst").user
    open_session(client, analista, workspace)

    assert client.get(TAGS).status_code == 200
    assert client.post(TAGS, {"name": "VIP", "color": "#174d43"}).status_code == 403


# --- Campos personalizados ---


def _criar_campo(workspace, **overrides) -> ContactField:
    from apps.crm.services import create_contact_field

    data = {
        "key": "numero_processo",
        "label": "N.º de processo",
        "field_type": ContactField.FieldType.TEXT,
        "options": [],
    }
    data.update(overrides)
    return create_contact_field(tenant=workspace.tenant, **data)


def test_criar_campo_personalizado_pela_web_e_obrigatorio_no_contacto(client, workspace):
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        FIELDS_NEW,
        {
            "key": "profissao",
            "label": "Profissão",
            "field_type": "text",
            "options_text": "",
            "is_required": "on",
            "position": "1",
            "is_active": "on",
        },
    )
    assert resposta.status_code == 302
    campo = ContactField.objects.unscoped().get(key="profissao")
    assert campo.is_required is True
    assert campo.is_active is True

    faltou = client.post(CONTACTS_NEW, contact_payload())
    assert faltou.status_code == 200
    assert "obrigatório" in faltou.content.decode()

    valido = client.post(CONTACTS_NEW, contact_payload(cf_profissao="Professora"))
    assert valido.status_code == 302
    contact = Contact.objects.unscoped().get(phone="+244924111222")
    assert contact.custom_fields == {"profissao": "Professora"}
    assert (
        "Profissão"
        in client.get(reverse("crm:contact_detail", args=[contact.public_id])).content.decode()
    )


def test_campos_personalizados_validam_por_tipo(client, workspace):
    _criar_campo(workspace, key="idade", label="Idade", field_type="number")
    _criar_campo(workspace, key="nascimento", label="Nascimento", field_type="date")
    _criar_campo(
        workspace,
        key="interesse",
        label="Interesse",
        field_type="select",
        options=["Alto", "Baixo"],
    )
    _criar_campo(
        workspace,
        key="canais",
        label="Canais",
        field_type="multiselect",
        options=["Email", "Telefone"],
    )
    _criar_campo(workspace, key="aceita", label="Aceita contacto", field_type="boolean")
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        CONTACTS_NEW,
        contact_payload(
            cf_idade="32",
            cf_nascimento="1990-05-10",
            cf_interesse="Alto",
            cf_canais=["Email", "Telefone"],
            cf_aceita="on",
        ),
    )
    assert resposta.status_code == 302
    contact = Contact.objects.unscoped().get(phone="+244924111222")
    assert contact.custom_fields == {
        "idade": 32.0,
        "nascimento": "1990-05-10",
        "interesse": "Alto",
        "canais": ["Email", "Telefone"],
        "aceita": True,
    }

    invalido = client.post(
        CONTACTS_NEW,
        contact_payload(phone="924999888", cf_interesse="Médio", cf_nascimento="ontem"),
    )
    assert invalido.status_code == 200
    assert not Contact.objects.unscoped().filter(phone="+244924999888").exists()


def test_campo_inactivo_preserva_valor_guardado(client, workspace):
    campo = _criar_campo(workspace)
    contact = make_contact(workspace, custom_fields={"numero_processo": "123/26"})
    from apps.crm.services import update_contact_field

    update_contact_field(tenant=workspace.tenant, contact_field=campo, is_active=False)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        reverse("crm:contact_update", args=[contact.public_id]),
        contact_payload(
            first_name="Ana",
            last_name="Silva",
            phone="+244923456789",
            email="ana@example.com",
            owner=workspace.owner.pk,
        ),
    )
    assert resposta.status_code == 302
    contact.refresh_from_db()
    assert contact.custom_fields == {"numero_processo": "123/26"}


def test_analista_nao_acede_a_campos_personalizados(client, workspace):
    analista = add_user_to(workspace, "analista@example.com", "analyst").user
    open_session(client, analista, workspace)

    assert client.get(FIELDS).status_code == 403
    assert client.get(FIELDS_NEW).status_code == 403


# --- Importação e exportação CSV ---


def _csv(rows: str) -> SimpleUploadedFile:
    return SimpleUploadedFile("contactos.csv", rows.encode("utf-8"), content_type="text/csv")


def test_importar_csv_valida_deduplica_e_reporta_erros(client, workspace):
    open_session(client, workspace.owner, workspace)
    ficheiro = _csv(
        "first_name,last_name,phone,email,company,source,category,status,tags\n"
        "Joana,Pereira,924111222,joana@example.com,Empresa X,,,customer,VIP;Novo\n"
        "Rui,Gomes,,rui@example.com,,,,,\n"
        "Ana,Silva,924111222,ana@example.com,,,,\n"
        ",Mau,924999888,,,,,\n"
        "Nuno,Erro,924777666,email-invalido,,,,,\n"
    )

    resposta = client.post(IMPORT, {"file": ficheiro})

    assert resposta.status_code == 200
    result = resposta.context["result"]
    assert result.created == 2
    assert result.skipped == 1
    assert [erro["line"] for erro in result.errors] == [5, 6]
    assert "first_name" in result.errors[0]["message"]
    assert "Email inválido" in result.errors[1]["message"]

    joana = Contact.objects.unscoped().get(phone="+244924111222")
    assert joana.first_name == "Joana"
    assert joana.source == Contact.Source.IMPORT
    assert joana.status == Contact.Status.CUSTOMER
    with tenant_context(workspace.tenant):
        assert sorted(joana.tags.values_list("name", flat=True)) == ["Novo", "VIP"]
    assert (
        Activity.objects.unscoped()
        .filter(contact=joana, description="Contacto importado.")
        .exists()
    )
    assert Contact.objects.unscoped().count() == 2


def test_importar_csv_recusa_colunas_desconhecidas_e_ficheiro_invalido(client, workspace):
    open_session(client, workspace.owner, workspace)

    desconhecida = _csv("first_name,telefone\nAna,923456789\n")
    resposta = client.post(IMPORT, {"file": desconhecida})
    assert resposta.status_code == 200
    assert "Colunas desconhecidas" in resposta.content.decode()

    sem_obrigatoria = _csv("last_name,phone\nSilva,923456789\n")
    resposta = client.post(IMPORT, {"file": sem_obrigatoria})
    assert "first_name" in resposta.content.decode()

    nao_utf8 = SimpleUploadedFile(
        "contactos.csv", "first_name\nJoão\n".encode("latin-1"), content_type="text/csv"
    )
    resposta = client.post(IMPORT, {"file": nao_utf8})
    assert "UTF-8" in resposta.content.decode()

    assert Contact.objects.unscoped().count() == 0


def test_agente_nao_pode_importar_contactos(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    assert client.get(IMPORT).status_code == 403
    assert client.post(IMPORT, {"file": _csv("first_name\nAna\n")}).status_code == 403


def test_exportar_csv_usa_as_colunas_de_importacao_e_respeita_filtros(client, workspace):
    make_contact(workspace, first_name="Do Owner", phone="+244923000111")
    make_contact(workspace, first_name="Do Agente", phone="+244923000222")
    open_session(client, workspace.owner, workspace)

    resposta = client.get(EXPORT, {"q": "Agente"})

    assert resposta.status_code == 200
    assert resposta["Content-Type"].startswith("text/csv")
    assert "attachment" in resposta["Content-Disposition"]
    conteudo = resposta.content.decode("utf-8-sig")
    assert conteudo.splitlines()[0] == (
        "first_name,last_name,phone,email,company,source,category,status,tags"
    )
    assert "Do Agente" in conteudo
    assert "Do Owner" not in conteudo


def test_agente_nao_pode_exportar_contactos(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    assert client.get(EXPORT).status_code == 403


def test_csv_exportado_pode_ser_reimportado(client, workspace):
    make_contact(workspace, first_name="Joana", phone="+244923000111")
    open_session(client, workspace.owner, workspace)

    exportado = client.get(EXPORT).content
    Contact.objects.unscoped().all().delete()

    resposta = client.post(
        IMPORT,
        {"file": SimpleUploadedFile("volta.csv", exportado, content_type="text/csv")},
    )

    assert resposta.context["result"].created == 1
    assert Contact.objects.unscoped().get().first_name == "Joana"


# --- Leads ---


def test_criar_e_actualizar_lead_regista_historico(client, workspace):
    contact = make_contact(workspace)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        LEADS_NEW,
        {
            "title": "Plano anual",
            "contact": contact.pk,
            "origin": "site",
            "interest_level": "high",
            "priority": "high",
            "status": "new",
            "owner": "",
            "estimated_value": "1500.50",
            "lost_reason": "",
        },
    )
    assert resposta.status_code == 302
    lead = Lead.objects.unscoped().get(title="Plano anual")
    assert lead.owner == workspace.owner
    assert str(lead.estimated_value) == "1500.50"
    assert (
        Activity.objects.unscoped()
        .filter(contact=contact, description="Lead criado: Plano anual.")
        .exists()
    )

    url = reverse("crm:lead_update", args=[lead.public_id])
    resposta = client.post(
        url,
        {
            "title": "Plano anual",
            "contact": contact.pk,
            "origin": "site",
            "interest_level": "high",
            "priority": "high",
            "status": "qualified",
            "owner": workspace.owner.pk,
            "estimated_value": "1500.50",
            "lost_reason": "",
        },
    )
    assert resposta.status_code == 302
    lead.refresh_from_db()
    assert lead.status == Lead.Status.QUALIFIED
    assert (
        Activity.objects.unscoped()
        .filter(
            contact=contact,
            type=Activity.Type.STAGE_CHANGE,
            description__contains="Novo → Qualificado",
        )
        .exists()
    )


def test_lead_perdido_exige_motivo_e_lead_convertido_torna_contacto_cliente(client, workspace):
    contact = make_contact(workspace)
    open_session(client, workspace.owner, workspace)
    client.post(
        LEADS_NEW,
        {
            "title": "Seguro",
            "contact": contact.pk,
            "origin": "",
            "interest_level": "medium",
            "priority": "medium",
            "status": "new",
            "owner": "",
            "estimated_value": "",
            "lost_reason": "",
        },
    )
    lead = Lead.objects.unscoped().get(title="Seguro")
    url = reverse("crm:lead_update", args=[lead.public_id])
    dados = {
        "title": "Seguro",
        "contact": contact.pk,
        "origin": "",
        "interest_level": "medium",
        "priority": "medium",
        "status": "lost",
        "owner": "",
        "estimated_value": "",
        "lost_reason": "",
    }

    resposta = client.post(url, dados)
    assert resposta.status_code == 200
    assert "motivo de perda" in resposta.content.decode().lower()
    lead.refresh_from_db()
    assert lead.status == Lead.Status.NEW

    resposta = client.post(reverse("crm:lead_convert", args=[lead.public_id]))
    assert resposta.status_code == 302
    lead.refresh_from_db()
    contact.refresh_from_db()
    assert lead.status == Lead.Status.CONVERTED
    assert lead.converted_at is not None
    assert contact.status == Contact.Status.CUSTOMER
    assert (
        Activity.objects.unscoped()
        .filter(
            contact=contact,
            type=Activity.Type.STAGE_CHANGE,
            description__contains="Convertido",
        )
        .exists()
    )


def test_agente_so_ve_os_seus_leads_e_o_analista_nao_gera_leads(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    analista = add_user_to(workspace, "analista@example.com", "analyst").user
    do_owner = create_lead(tenant=workspace.tenant, actor=workspace.owner, title="Lead do owner")
    do_agente = create_lead(tenant=workspace.tenant, actor=agente, title="Lead do agente")

    open_session(client, agente, workspace)
    resposta = client.get(LEADS)
    assert [lead.pk for lead in resposta.context["leads"]] == [do_agente.pk]
    assert client.get(reverse("crm:lead_update", args=[do_owner.public_id])).status_code == 404

    open_session(client, analista, workspace)
    assert client.get(LEADS).status_code == 200
    assert client.get(LEADS_NEW).status_code == 403
    assert client.post(reverse("crm:lead_convert", args=[do_agente.public_id])).status_code == 403


def test_pesquisa_e_filtro_de_leads(client, workspace):
    make_contact(workspace)
    create_lead(tenant=workspace.tenant, actor=workspace.owner, title="Seguro vida", status="new")
    create_lead(
        tenant=workspace.tenant, actor=workspace.owner, title="Seguro carro", status="qualified"
    )
    open_session(client, workspace.owner, workspace)

    assert len(client.get(LEADS, {"q": "vida"}).context["leads"]) == 1
    assert len(client.get(LEADS, {"status": "qualified"}).context["leads"]) == 1


# --- Tarefas ---


def test_criar_tarefa_notifica_responsavel_e_regista_historico(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    contact = make_contact(workspace)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        TASKS_NEW,
        {
            "title": "Ligar ao cliente",
            "description": "Confirmar dados",
            "priority": "high",
            "status": "pending",
            "assignee": agente.pk,
            "contact": contact.pk,
            "due_at": "",
        },
    )

    assert resposta.status_code == 302
    task = Task.objects.unscoped().get(title="Ligar ao cliente")
    assert task.created_by == workspace.owner
    assert task.assignee == agente
    assert Activity.objects.unscoped().filter(contact=contact, type=Activity.Type.TASK).exists()
    notification = Notification.objects.unscoped().get(user=agente, type="task.assigned")
    assert "Ligar ao cliente" in notification.title
    assert notification.link == reverse("crm:contact_detail", args=[contact.public_id])


def test_responsavel_da_tarefa_tem_de_ser_membro_activo(workspace):
    estranho = make_user("estranho@example.com")

    with pytest.raises(ValidationError, match="membro activo"):
        create_task(tenant=workspace.tenant, actor=workspace.owner, title="X", assignee=estranho)


def test_tarefas_atrasadas_e_concluir_tarefa(client, workspace):
    contact = make_contact(workspace)
    atrasada = create_task(
        tenant=workspace.tenant,
        actor=workspace.owner,
        title="Tarefa atrasada",
        assignee=workspace.owner,
        contact=contact,
        due_at=timezone.now() - timedelta(days=1),
    )
    create_task(
        tenant=workspace.tenant,
        actor=workspace.owner,
        title="Tarefa futura",
        assignee=workspace.owner,
        due_at=timezone.now() + timedelta(days=2),
    )
    open_session(client, workspace.owner, workspace)

    resposta = client.get(TASKS, {"scope": "overdue"})
    assert [task.pk for task in resposta.context["tasks"]] == [atrasada.pk]
    assert "Atrasada" in resposta.content.decode()

    resposta = client.post(reverse("crm:task_complete", args=[atrasada.public_id]))
    assert resposta.status_code == 302
    atrasada.refresh_from_db()
    assert atrasada.status == Task.Status.DONE
    assert atrasada.completed_at is not None
    assert atrasada.is_overdue is False
    assert (
        Activity.objects.unscoped()
        .filter(contact=contact, description="Tarefa concluída: Tarefa atrasada.")
        .exists()
    )


def test_agente_so_ve_as_suas_tarefas_e_nao_conclui_as_dos_outros(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    minha = create_task(
        tenant=workspace.tenant, actor=workspace.owner, title="Minha", assignee=agente
    )
    do_owner = create_task(
        tenant=workspace.tenant, actor=workspace.owner, title="Do owner", assignee=workspace.owner
    )
    open_session(client, agente, workspace)

    resposta = client.get(TASKS)
    assert [task.pk for task in resposta.context["tasks"]] == [minha.pk]
    assert client.post(reverse("crm:task_complete", args=[do_owner.public_id])).status_code == 404
    assert client.post(reverse("crm:task_complete", args=[minha.public_id])).status_code == 302


def test_analista_ve_tarefas_mas_nao_as_gera(client, workspace):
    analista = add_user_to(workspace, "analista@example.com", "analyst").user
    open_session(client, analista, workspace)

    assert client.get(TASKS).status_code == 200
    assert client.get(TASKS_NEW).status_code == 403


# --- Notas e navegação ---


def test_adicionar_nota_ao_contacto(client, workspace):
    contact = make_contact(workspace)
    open_session(client, workspace.owner, workspace)

    resposta = client.post(
        reverse("crm:contact_note", args=[contact.public_id]),
        {"text": "Cliente pediu contacto na sexta."},
    )

    assert resposta.status_code == 302
    activity = Activity.objects.unscoped().get(contact=contact, type=Activity.Type.NOTE)
    assert activity.description == "Cliente pediu contacto na sexta."
    assert activity.actor == workspace.owner
    conteudo = client.get(reverse("crm:contact_detail", args=[contact.public_id])).content.decode()
    assert "Cliente pediu contacto na sexta." in conteudo


def test_adicionar_nota_no_servico_recusa_texto_vazio(workspace):
    contact = make_contact(workspace)

    with pytest.raises(ValidationError):
        add_note(tenant=workspace.tenant, contact=contact, text="   ", actor=workspace.owner)


def test_servico_de_conversao_e_actualizacao_de_lead(workspace):
    contact = make_contact(workspace)
    lead = create_lead(
        tenant=workspace.tenant, actor=workspace.owner, title="Lead", contact=contact
    )

    update_lead(tenant=workspace.tenant, lead=lead, actor=workspace.owner, priority="high")
    lead.refresh_from_db()
    assert lead.priority == "high"

    convert_lead(tenant=workspace.tenant, lead=lead, actor=workspace.owner)
    lead.refresh_from_db()
    contact.refresh_from_db()
    assert lead.status == Lead.Status.CONVERTED
    assert contact.status == Contact.Status.CUSTOMER


def test_menu_lateral_mostra_os_modulos_do_crm(client, workspace):
    open_session(client, workspace.owner, workspace)

    conteudo = client.get(reverse("core:home")).content.decode()

    assert f'href="{CONTACTS}"' in conteudo
    assert f'href="{LEADS}"' in conteudo
    assert f'href="{TASKS}"' in conteudo


def test_dashboard_mostra_contagem_real_de_contactos_respeitando_o_ambito(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    make_contact(workspace, first_name="Do Owner", phone="+244923000111")
    make_contact(
        workspace, first_name="Do Agente", phone="+244923000222", owner=agente, actor=agente
    )

    open_session(client, workspace.owner, workspace)
    resposta = client.get(reverse("core:home"))
    assert resposta.context["contact_count"] == 2
    assert "Contactos" in resposta.content.decode()

    open_session(client, agente, workspace)
    resposta = client.get(reverse("core:home"))
    assert resposta.context["contact_count"] == 1
    assert resposta.context["contacts_period"] == "Atribuídos a ti"


def test_agente_so_pode_atribuir_registos_a_si_proprio(client, workspace):
    agente = add_user_to(workspace, "agente@example.com", "agent").user
    open_session(client, agente, workspace)

    assert list(client.get(CONTACTS_NEW).context["form"].fields["owner"].queryset) == [agente]
    assert list(client.get(LEADS_NEW).context["form"].fields["owner"].queryset) == [agente]
    assert list(client.get(TASKS_NEW).context["form"].fields["assignee"].queryset) == [agente]


def test_scoped_contacts_devolve_tudo_para_supervisor(workspace):
    supervisor = add_user_to(workspace, "sup@example.com", "supervisor")
    contact = make_contact(workspace)

    with tenant_context(workspace.tenant):
        assert list(scoped_contacts(Contact.objects.all(), supervisor.user, supervisor)) == [
            contact
        ]
    assert supervisor.status == Membership.Status.ACTIVE
