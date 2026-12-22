"""Bootstrap inicial do superadmin pela imagem de deploy."""

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


def configurar_bootstrap(monkeypatch, *, email, password="Bootstrap-forte-123"):
    monkeypatch.setenv("DJANGO_SUPERUSER_EMAIL", email)
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", password)
    monkeypatch.setenv("DJANGO_SUPERUSER_FULL_NAME", "Admin Bootstrap")


def test_bootstrap_cria_superadmin_com_password(monkeypatch):
    configurar_bootstrap(monkeypatch, email="bootstrap@exemplo.ao")

    call_command("bootstrap_platform_admin")

    user = User.objects.get(email="bootstrap@exemplo.ao")
    assert user.is_platform_admin
    assert user.is_active
    assert user.full_name == "Admin Bootstrap"
    assert user.check_password("Bootstrap-forte-123")


def test_bootstrap_promove_utilizador_sem_repor_password_existente(monkeypatch):
    user = User.objects.create_user(
        email="existente@exemplo.ao",
        full_name="Admin Existente",
        password="Password-ja-alterada-456",
    )
    configurar_bootstrap(monkeypatch, email=user.email)

    call_command("bootstrap_platform_admin")

    user.refresh_from_db()
    assert user.is_platform_admin
    assert user.check_password("Password-ja-alterada-456")
    assert not user.check_password("Bootstrap-forte-123")


def test_bootstrap_define_password_se_a_conta_ainda_nao_tiver_uma(monkeypatch):
    user = User.objects.create_user(
        email="sem-password@exemplo.ao",
        full_name="Conta Pendente",
        password=None,
    )
    configurar_bootstrap(monkeypatch, email=user.email)

    call_command("bootstrap_platform_admin")

    user.refresh_from_db()
    assert user.is_platform_admin
    assert user.check_password("Bootstrap-forte-123")


def test_bootstrap_exige_password_ao_criar_conta_nova(monkeypatch):
    configurar_bootstrap(monkeypatch, email="sem-password@exemplo.ao", password="")

    with pytest.raises(CommandError, match="obrigatório"):
        call_command("bootstrap_platform_admin")

    assert not User.objects.filter(email="sem-password@exemplo.ao").exists()


def test_bootstrap_exige_password_para_conta_existente_sem_password(monkeypatch):
    user = User.objects.create_user(
        email="sem-password@exemplo.ao",
        full_name="Conta Pendente",
        password=None,
    )
    configurar_bootstrap(monkeypatch, email=user.email, password="")

    with pytest.raises(CommandError, match="password utilizável"):
        call_command("bootstrap_platform_admin")

    user.refresh_from_db()
    assert not user.is_platform_admin
    assert not user.has_usable_password()
