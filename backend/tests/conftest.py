import io
import os

import pytest
from django.core.management import call_command
from django.test import Client

# As settings de staging/produção recusam-se a arrancar sem estas variáveis
# (falhar cedo é intencional). Os testes que as importam precisam delas em
# qualquer ambiente — host local com `.env`, container Docker ou CI.
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "testserver")
os.environ.setdefault("DJANGO_CSRF_TRUSTED_ORIGINS", "https://testserver")


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    """Papéis e permissões do sistema, como em qualquer deploy."""
    with django_db_blocker.unblock():
        call_command("seed_roles", stdout=io.StringIO())


@pytest.fixture(autouse=True)
def _tenant_context_isolated():
    """O contexto de tenant nunca pode escapar de um teste para o seguinte."""
    from apps.tenants.context import clear_tenant_context, get_current_tenant

    clear_tenant_context()
    yield
    assert get_current_tenant() is None, "o contexto de tenant não foi limpo após o teste"
    clear_tenant_context()


@pytest.fixture(autouse=True)
def contadores_de_login_limpos():
    """Os contadores de login (Redis) vivem entre pedidos: limpa-os entre testes.

    Sem isto, falhas acumuladas de um teste bloqueiam o login noutro (tanto o
    throttle manual do formulário como o `ScopedRateThrottle` do DRF).
    """
    _limpar_contadores_login()
    yield
    _limpar_contadores_login()


def _limpar_contadores_login():
    from django.core.cache import cache

    # O backend Redis do Django não expõe `delete_pattern`; usa o cliente directo.
    cliente = cache._cache.get_client(write=True)
    # Cobre o throttle manual (`login-throttle:...`) e o do DRF (`throttle_login_...`).
    chaves = cliente.keys("*throttle*")
    if chaves:
        cliente.delete(*chaves)


@pytest.fixture
def client() -> Client:
    return Client()


@pytest.fixture
def api_client():
    from rest_framework.test import APIClient

    return APIClient()


@pytest.fixture
def workspace_factory():
    from tests.factories import make_workspace

    return make_workspace


@pytest.fixture
def workspace(workspace_factory):
    return workspace_factory("Empresa A")


@pytest.fixture
def other_workspace(workspace_factory):
    """Uma segunda organização, noutro tenant, para os testes de acesso cruzado."""
    return workspace_factory("Empresa B")
