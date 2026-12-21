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
    assert 'seed_roles' in script
    assert 'seed_plans' in script
    assert 'AUTO_MIGRATE' in script
    assert 'exec "$@"' in script

    docker = dockerfile.read_text(encoding='utf-8')
    assert 'ENTRYPOINT ["entrypoint.sh"]' in docker
    assert 'entrypoint.sh' in docker
