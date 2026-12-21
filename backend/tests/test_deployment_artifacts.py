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
