"""Guardas de configuração: impedem regressões de segurança entre ambientes."""


def test_ambiente_de_testes_nao_tem_debug():
    from django.conf import settings

    assert settings.DEBUG is False


def test_desenvolvimento_e_producao_estao_separados():
    from config.settings import development, production

    assert development.DEBUG is True
    assert production.DEBUG is False
    assert production.SESSION_COOKIE_SECURE is True
    assert production.CSRF_COOKIE_SECURE is True
    assert production.SECURE_HSTS_SECONDS > 0


def test_staging_herda_o_rigor_de_producao():
    from config.settings import production, staging

    assert staging.DEBUG is False
    assert staging.SECURE_SSL_REDIRECT == production.SECURE_SSL_REDIRECT


def test_base_de_dados_e_postgres():
    from django.conf import settings

    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"


def test_timezone_de_angola():
    from django.conf import settings

    assert settings.TIME_ZONE == "Africa/Luanda"


def test_staging_definido_nas_settings_disponiveis():
    import importlib

    for modulo in ("development", "staging", "production", "testing"):
        assert importlib.import_module(f"config.settings.{modulo}") is not None
