"""API REST da Sprint 02: token, /me/, organizações e isolamento entre tenants (PRD 5.3)."""
import pytest
from rest_framework.authtoken.models import Token

from apps.tenants.context import get_current_tenant
from tests.factories import DEFAULT_PASSWORD, add_user_to

pytestmark = pytest.mark.django_db

TOKEN_URL = "/api/v1/auth/token/"
ME_URL = "/api/v1/me/"
ORGS_URL = "/api/v1/organizations/"
CURRENT_URL = "/api/v1/organizations/current/"


@pytest.fixture
def autenticar(api_client, workspace):
    """Cliente API autenticado com o token do owner do workspace."""
    token, _ = Token.objects.get_or_create(user=workspace.owner)
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return api_client


def pedir_token(client, email, password=DEFAULT_PASSWORD):
    return client.post(TOKEN_URL, {"email": email, "password": password}, format="json")


# --- Autenticação por token ---


def test_token_e_concedido_com_credenciais_validas(api_client, workspace):
    resposta = pedir_token(api_client, workspace.owner.email)

    assert resposta.status_code == 200
    assert resposta.data["token"]
    assert resposta.data["user"]["email"] == workspace.owner.email


def test_token_e_recusado_com_password_errada(api_client, workspace):
    resposta = pedir_token(api_client, workspace.owner.email, password="errada-123")

    assert resposta.status_code == 400
    assert "inválidos" in str(resposta.data)


def test_token_e_recusado_com_email_desconhecido(api_client, workspace):
    resposta = pedir_token(api_client, "nao-existe@example.com")

    assert resposta.status_code == 400
    # Mesma mensagem do password errada: não revela contas existentes.
    assert "inválidos" in str(resposta.data)


def test_me_exige_autenticacao(api_client):
    assert api_client.get(ME_URL).status_code == 401


def test_me_devolve_utilizador_e_memberships(autenticar, workspace):
    resposta = autenticar.get(ME_URL)

    assert resposta.status_code == 200
    assert resposta.data["user"]["email"] == workspace.owner.email
    assert len(resposta.data["memberships"]) == 1
    membership = resposta.data["memberships"][0]
    assert membership["role"] == "owner"
    assert membership["organization"]["public_id"] == str(workspace.public_id)


def test_me_mostra_memberships_de_varios_tenants(autenticar, workspace, other_workspace):
    add_user_to(other_workspace, workspace.owner.email, "agent")

    resposta = autenticar.get(ME_URL)

    assert resposta.status_code == 200
    assert len(resposta.data["memberships"]) == 2


# --- Organizações ---


def test_listar_organizacoes_so_devolve_as_do_utilizador(autenticar, workspace, other_workspace):
    resposta = autenticar.get(ORGS_URL)

    assert resposta.status_code == 200
    public_ids = {org["public_id"] for org in resposta.data["results"]}
    assert public_ids == {str(workspace.public_id)}


def test_criar_organizacao_por_api(autenticar, workspace):
    dados = {"legal_name": "Nova Empresa", "email": "nova@empresa.ao", "country": "AO"}

    resposta = autenticar.post(ORGS_URL, dados, format="json")

    assert resposta.status_code == 201
    assert resposta.data["legal_name"] == "Nova Empresa"
    # O owner passa a ter duas memberships (a original e a nova).
    assert len(autenticar.get(ME_URL).data["memberships"]) == 2


def test_criar_organizacao_requer_autenticacao(api_client):
    resposta = api_client.post(
        ORGS_URL, {"legal_name": "X", "email": "x@x.ao", "country": "AO"}, format="json"
    )
    assert resposta.status_code == 401


# --- Organização activa via header X-Organization-ID ---


def test_current_sem_header_e_recusado(autenticar):
    assert autenticar.get(CURRENT_URL).status_code == 403


def test_current_devolve_a_organizacao_do_header(autenticar, workspace):
    resposta = autenticar.get(CURRENT_URL, HTTP_X_ORGANIZATION_ID=str(workspace.public_id))

    assert resposta.status_code == 200
    assert resposta.data["public_id"] == str(workspace.public_id)


def test_current_recusa_header_de_organizacao_alheia(autenticar, workspace, other_workspace):
    """Um utilizador não pode aceder aos dados de outra organização (PRD aceitação)."""
    resposta = autenticar.get(
        CURRENT_URL, HTTP_X_ORGANIZATION_ID=str(other_workspace.public_id)
    )

    assert resposta.status_code == 403
    assert resposta.data["error"]["code"] == "tenant_mismatch"


def test_current_recusa_header_invalido(autenticar):
    assert autenticar.get(CURRENT_URL, HTTP_X_ORGANIZATION_ID="nao-e-um-uuid").status_code == 403


def test_current_patch_actualiza_a_organizacao_activa(autenticar, workspace):
    resposta = autenticar.patch(
        CURRENT_URL,
        {"trading_name": "Nome Actualizado"},
        format="json",
        HTTP_X_ORGANIZATION_ID=str(workspace.public_id),
    )

    assert resposta.status_code == 200
    assert resposta.data["trading_name"] == "Nome Actualizado"
    workspace.organization.refresh_from_db()
    assert workspace.organization.trading_name == "Nome Actualizado"


def test_current_patch_do_owner_nao_toca_noutra_organizacao(
    autenticar, workspace, other_workspace
):
    """Mesmo com o header da organização própria, o serviço valida o tenant."""
    resposta = autenticar.patch(
        CURRENT_URL,
        {"trading_name": "Mudou"},
        format="json",
        HTTP_X_ORGANIZATION_ID=str(workspace.public_id),
    )

    assert resposta.status_code == 200
    other_workspace.organization.refresh_from_db()
    assert other_workspace.organization.trading_name != "Mudou"


def test_current_patch_e_negado_a_quem_nao_tem_permissao(api_client, workspace):
    """Agent não tem `tenant.update` (matriz de permissões) — negar por defeito."""
    agente_membership = add_user_to(workspace, "atendente@example.com", "agent")
    token, _ = Token.objects.get_or_create(user=agente_membership.user)
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    resposta = api_client.patch(
        CURRENT_URL,
        {"trading_name": "Nao Pode"},
        format="json",
        HTTP_X_ORGANIZATION_ID=str(workspace.public_id),
    )

    assert resposta.status_code == 403


# --- O contexto de tenant nunca escapa de um pedido API ---


def test_contexto_de_tenant_e_limpo_apos_pedido_api(autenticar, workspace):
    autenticar.get(CURRENT_URL, HTTP_X_ORGANIZATION_ID=str(workspace.public_id))

    assert get_current_tenant() is None
