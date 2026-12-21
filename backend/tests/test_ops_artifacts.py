from pathlib import Path


def test_backup_and_ops_artifacts_exist():
    root = Path(__file__).resolve().parents[2]
    backup = root / 'scripts' / 'backup_db.ps1'
    restore = root / 'scripts' / 'restore_db.ps1'
    ops = root / 'docs' / 'OPERATIONS.md'
    assert backup.exists()
    assert restore.exists()
    assert ops.exists()
    assert 'pg_dump' in backup.read_text(encoding='utf-8')
    assert 'pg_restore' in restore.read_text(encoding='utf-8')
    assert '/health/' in ops.read_text(encoding='utf-8')
