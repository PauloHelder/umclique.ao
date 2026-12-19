"""Isolamento multi-tenant nas primitivas (PRD 5.3, DATABASE_DESIGN.md §1.1)."""

import pytest
from celery import shared_task
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Count

from apps.organizations.models import Membership, Organization
from apps.organizations.permissions import system_role
from apps.tenants.context import get_current_tenant, tenant_context
from apps.tenants.exceptions import TenantContextMissing, TenantMismatch, TenantMissing
from apps.tenants.models import Tenant
from apps.tenants.tasks import TenantTask
from tests.factories import add_user_to, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def pair(workspace, other_workspace):
    """Duas organizações em tenants diferentes, cada uma com dois membros."""
    add_user_to(workspace, "a-agent@example.com", "agent")
    add_user_to(other_workspace, "b-agent@example.com", "agent")
    return workspace, other_workspace


# --- Camada 1: filtro automático por queryset ---


def test_queryset_so_devolve_o_tenant_activo(pair):
    a, _b = pair

    with tenant_context(a.tenant):
        assert [org.pk for org in Organization.objects.all()] == [a.organization_id]
        assert Membership.objects.count() == 2
        assert a.tenant.memberships.count() == 2


def test_gestores_reversos_tambem_filtram(pair):
    a, b = pair

    with tenant_context(a.tenant):
        assert a.organization.memberships.count() == 2
        assert b.organization.memberships.count() == 0


def test_unscoped_acede_a_todos_os_tenants(pair):
    assert Membership.objects.unscoped().count() == 4
    assert Organization.objects.unscoped().count() == 2


def test_unscoped_ignora_o_tenant_activo(pair):
    # `unscoped()` é uma decisão explícita: vale em qualquer contexto.
    with tenant_context(pair[0].tenant):
        assert Membership.objects.unscoped().count() == 4
        assert [org.pk for org in Organization.objects.unscoped().order_by("pk")] == sorted(
            [pair[0].organization_id, pair[1].organization_id]
        )


def test_o_filtro_usa_o_tenant_activo_na_altura_da_consulta(pair):
    a, b = pair

    # Criado sem tenant; avaliado dentro de cada contexto.
    memberships = Membership.objects.all()
    with tenant_context(a.tenant):
        assert memberships.count() == 2
    with tenant_context(b.tenant):
        assert memberships.count() == 2
    assert Membership.objects.unscoped().count() == 4


# --- Negar por defeito: sem tenant no contexto, nada é avaliado ---


@pytest.fixture
def queryset(pair):
    a, _ = pair
    return Membership.objects.filter(organization_id=a.organization_id)


@pytest.mark.parametrize(
    "operacao",
    [
        lambda qs: list(qs),
        lambda qs: qs[0],
        lambda qs: bool(qs),
        lambda qs: len(qs),
        lambda qs: next(iter(qs)),
        lambda qs: list(qs.iterator()),
        lambda qs: qs.get(pk=1),
        lambda qs: qs.first(),
        lambda qs: qs.last(),
        lambda qs: qs.earliest("pk"),
        lambda qs: qs.latest("pk"),
        lambda qs: qs.count(),
        lambda qs: qs.exists(),
        lambda qs: qs.aggregate(total=Count("id")),
        lambda qs: list(qs.values_list("pk", flat=True)),
        lambda qs: qs.explain(),
        lambda qs: qs.select_related("user").count(),
        lambda qs: qs.distinct().count(),
        lambda qs: qs.none().count(),
    ],
    ids=[
        "list",
        "getitem",
        "bool",
        "len",
        "iter",
        "iterator",
        "get",
        "first",
        "last",
        "earliest",
        "latest",
        "count",
        "exists",
        "aggregate",
        "values_list",
        "explain",
        "select_related",
        "distinct",
        "none",
    ],
)
def test_sem_tenant_nenhuma_leitura_e_executada(queryset, operacao):
    with pytest.raises(TenantContextMissing):
        operacao(queryset)


def test_sem_tenant_o_filtro_e_aplicado_mas_so_falha_na_avaliacao(queryset):
    # Construir o queryset não executa nada; a falha acontece ao avaliar.
    assert queryset.filter(status="active").exclude(status="invited").query is not None
    with pytest.raises(TenantContextMissing):
        queryset.count()


def test_sem_tenant_subconsulta_tambem_falha(pair):
    a, _ = pair

    with pytest.raises(TenantContextMissing):
        Organization.objects.unscoped().filter(
            pk__in=Organization.objects.filter(legal_name=a.organization.legal_name)
        ).count()


def test_sem_tenant_update_falha(queryset):
    with pytest.raises(TenantContextMissing):
        queryset.update(status="suspended")


def test_sem_tenant_delete_falha(queryset):
    with pytest.raises(TenantContextMissing):
        queryset.delete()


def test_sem_tenant_create_falha(pair):
    a, _ = pair

    with pytest.raises(TenantContextMissing):
        Membership.objects.create(organization=a.organization)


def test_sem_tenant_bulk_create_falha(pair):
    a, _ = pair
    membership = Membership(tenant=a.tenant, organization=a.organization, user=a.owner)

    with pytest.raises(TenantContextMissing):
        Membership.objects.bulk_create([membership])


# --- Escritas: tenant obrigatório e consistente ---


def test_guardar_sem_tenant_falha(pair):
    a, _ = pair

    with pytest.raises(TenantMissing):
        Membership(user=a.owner, organization=a.organization, role=a.membership.role).save()


def test_guardar_noutro_tenant_falha(pair):
    a, b = pair

    with tenant_context(a.tenant), pytest.raises(TenantMismatch):
        Membership(
            tenant=b.tenant,
            organization=b.organization,
            user=make_user("novo@example.com"),
            role=system_role("agent"),
        ).save()


def test_ligar_entidades_de_tenants_diferentes_falha(pair):
    a, b = pair

    with pytest.raises(TenantMismatch):
        Membership(
            tenant=a.tenant,
            organization=b.organization,  # pertence ao tenant B
            user=make_user("novo@example.com"),
            role=system_role("agent"),
        ).save()


def test_bulk_create_recusa_outro_tenant(pair):
    a, b = pair

    with tenant_context(a.tenant), pytest.raises(TenantMismatch):
        Membership.objects.bulk_create(
            [Membership(tenant=b.tenant, organization=b.organization, user=a.owner)]
        )


def test_update_nao_muda_o_tenant_do_registo(pair):
    a, b = pair

    with tenant_context(a.tenant), pytest.raises(ValueError):
        Membership.objects.update(tenant=b.tenant)


def test_update_so_altera_o_tenant_activo(pair):
    a, b = pair

    with tenant_context(a.tenant):
        Membership.objects.update(status=Membership.Status.SUSPENDED)

    statuses_b = set(Membership.objects.unscoped().filter(tenant=b.tenant).values_list("status", flat=True))
    assert statuses_b == {Membership.Status.ACTIVE}


def test_update_unscoped_e_explicito_e_altera_todos(pair):
    a, _ = pair

    with tenant_context(a.tenant):
        Membership.objects.unscoped().update(status=Membership.Status.SUSPENDED)

    assert Membership.objects.unscoped().filter(status=Membership.Status.SUSPENDED).count() == 4


def test_delete_so_apaga_do_tenant_activo(pair):
    a, b = pair

    with tenant_context(a.tenant):
        Membership.objects.all().delete()

    assert Membership.objects.unscoped().filter(tenant=a.tenant).count() == 0
    assert Membership.objects.unscoped().filter(tenant=b.tenant).count() == 2


# --- Unicidade global versus unicidade por tenant ---


def test_nif_e_unico_em_toda_a_plataforma(pair):
    a, b = pair
    b.organization.nif = "5151501501"
    b.organization.save()
    a.organization.nif = "5151501501"

    with tenant_context(a.tenant), pytest.raises(ValidationError) as error:
        a.organization.full_clean()

    assert "nif" in error.value.message_dict


def test_nif_duplicado_e_rejeitado_pela_base_de_dados(pair):
    a, b = pair
    b.organization.nif = "5151501501"
    b.organization.save()
    a.organization.nif = "5151501501"

    with pytest.raises(IntegrityError):
        a.organization.save()


# --- Contexto ---


def test_tenant_context_repoe_o_contexto_anterior(pair):
    a, b = pair

    with tenant_context(a.tenant):
        with tenant_context(b.tenant):
            assert get_current_tenant() is b.tenant
        assert get_current_tenant() is a.tenant
    assert get_current_tenant() is None


def test_tenant_context_limpa_mesmo_com_erro(pair):
    a, _ = pair

    with pytest.raises(RuntimeError), tenant_context(a.tenant):
        raise RuntimeError("falha")

    assert get_current_tenant() is None


# --- Camada 4: tarefas Celery ---


@shared_task(base=TenantTask, bind=True, name="tests.memberships_do_tenant")
def memberships_do_tenant(self, *, tenant_id):
    return sorted(Membership.objects.values_list("pk", flat=True))


def test_task_sem_tenant_id_e_recusada_no_envio(pair):
    # O Celery valida os argumentos no `.delay()`: esquecer o tenant falha de imediato.
    with pytest.raises(TypeError):
        memberships_do_tenant.delay()


def test_task_recebe_o_tenant_do_payload(pair):
    _a, b = pair

    esperado = sorted(
        Membership.objects.unscoped().filter(tenant=b.tenant).values_list("pk", flat=True)
    )

    assert memberships_do_tenant(tenant_id=b.tenant_id) == esperado
    # Em modo eager (testing.py) o `.delay()` segue o mesmo caminho.
    assert memberships_do_tenant.delay(tenant_id=b.tenant_id).get() == esperado


def test_task_com_tenant_inexistente_falha(pair):
    with pytest.raises(Tenant.DoesNotExist):
        memberships_do_tenant(tenant_id=999999)


def test_tenant_nao_e_filtrado_por_contexto(pair):
    # `Tenant` é a raiz do isolamento: é global por definição.
    assert Tenant.objects.count() == 2
