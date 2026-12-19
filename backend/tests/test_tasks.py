from apps.core.tasks import ping


def test_ping_task_executa():
    # Em `testing.py` o Celery corre em modo eager: a task executa de imediato.
    assert ping.delay().get() == "pong"


def test_ping_task_registada_na_app_celery():
    from config.celery import app

    assert "core.ping" in app.tasks
