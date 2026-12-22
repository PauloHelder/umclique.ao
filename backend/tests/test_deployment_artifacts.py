from pathlib import Path


def test_deployment_artifacts_exist():
    root = Path(__file__).resolve().parents[2]
    assert (root / 'docs' / 'DEPLOYMENT.md').exists()
    assert (root / 'infrastructure' / 'easypanel' / 'README.md').exists()
    text = (root / 'docs' / 'DEPLOYMENT.md').read_text(encoding='utf-8')
    assert 'Easypanel' in text
    assert '/health/' in text
    assert 'worker' in text
    assert 'beat' in text


def test_entrypoint_and_dockerfile_prepare_o_arranque():
    """A imagem tem de aplicar migrate/collectstatic/seeds antes de servir (DEPLOYMENT.md)."""
    root = Path(__file__).resolve().parents[2]
    entrypoint = root / 'infrastructure' / 'docker' / 'entrypoint.sh'
    dockerfile = root / 'infrastructure' / 'docker' / 'Dockerfile'

    script = entrypoint.read_text(encoding='utf-8')
    assert 'migrate' in script
    assert 'collectstatic' in script
    assert "collectstatic --noinput" in script
    assert "--ignore input.css" not in script
    assert "seed_roles" in script
    assert "seed_plans" in script
    assert "RUN_DJANGO_SETUP" in script
    assert "bootstrap_platform_admin" in script
    assert 'AUTO_MIGRATE' in script
    assert 'exec "$@"' in script

    docker = dockerfile.read_text(encoding='utf-8')
    assert 'ENTRYPOINT ["entrypoint.sh"]' in docker
    assert 'entrypoint.sh' in docker
    # O CSS tem de ser compilado a partir das templates ANTES do collectstatic.
    assert 'AS assets' in docker
    assert 'npm run build' in docker
    assert 'COPY --from=assets' in docker


def test_worker_e_beat_nao_executam_setup_nem_migrations():
    root = Path(__file__).resolve().parents[2]
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    easypanel = (root / "infrastructure" / "easypanel" / "README.md").read_text(
        encoding="utf-8"
    )

    assert compose.count('RUN_DJANGO_SETUP: "false"') == 2
    assert compose.count('AUTO_MIGRATE: "false"') == 2
    assert easypanel.count("RUN_DJANGO_SETUP=false") >= 2
    assert "não é necessário alterar o command override" in easypanel


def test_collectstatic_de_producao_gera_o_manifesto():
    """Regressão: o collectstatic real (WhiteNoise Manifest) tem de passar.

    Corre com `config.settings.production` de verdade e sem padrões de ignore:
    a fonte Tailwind fica fora de `STATICFILES_DIRS`.
    """
    import json
    import os
    import subprocess
    import sys

    backend = Path(__file__).resolve().parents[2] / 'backend'
    tailwind_source = backend / 'frontend' / 'src' / 'input.css'
    assert tailwind_source.exists()
    assert not (backend / 'static' / 'src' / 'input.css').exists()
    assert '@import "tailwindcss";' in tailwind_source.read_text(encoding='utf-8')

    env = {
        **os.environ,
        'DJANGO_SETTINGS_MODULE': 'config.settings.production',
        'DJANGO_SECRET_KEY': 'chave-de-teste-' + 'x' * 40,
        'DJANGO_ALLOWED_HOSTS': 'example.com',
        'DJANGO_CSRF_TRUSTED_ORIGINS': 'https://example.com',
        'PUBLIC_BASE_URL': 'https://example.com',
        'DATABASE_URL': 'postgresql://user:pass@localhost:5432/umclique',
        'REDIS_URL': 'redis://localhost:6379/0',
        'DJANGO_SECURE_SSL_REDIRECT': 'false',
    }
    result = subprocess.run(
        [
            sys.executable, 'manage.py', 'collectstatic', '--noinput',
        ],
        check=False,
        cwd=backend,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, f'{result.stdout}\n{result.stderr}'

    manifest = json.loads(
        (backend / 'staticfiles' / 'staticfiles.json').read_text(encoding='utf-8')
    )
    paths = manifest['paths']
    assert 'css/app.css' in paths, 'o CSS compilado tem de estar no manifesto'
    assert not any(path.startswith('src/') for path in paths), (
        'ficheiros fonte não podem entrar no manifesto'
    )
    compiled_css = (backend / 'staticfiles' / paths['css/app.css']).read_text(
        encoding='utf-8'
    )
    assert '@import "tailwindcss"' not in compiled_css
