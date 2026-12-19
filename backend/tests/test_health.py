import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_health_base_de_dados_e_redis_operacionais(client):
    response = client.get(reverse("core:health"))

    assert response.status_code == 200
    body = response.json()
    assert body["db"] == "ok"
    assert body["redis"] == "ok"
    # Sem worker a correr o estado é `degraded`; com worker é `ok`. Nunca `down`.
    assert body["status"] in ("ok", "degraded")


def test_health_celery_reflect_o_estado_do_worker(client, monkeypatch):
    from apps.core import views

    monkeypatch.setattr(views, "_check_celery", lambda: "down")
    body = client.get(reverse("core:health")).json()
    assert body["celery"] == "down"
    assert body["status"] == "degraded"


def test_health_retorna_503_se_a_base_de_dados_falhar(client, monkeypatch):
    from apps.core import views

    monkeypatch.setattr(views, "_check_db", lambda: "down")
    response = client.get(reverse("core:health"))

    assert response.status_code == 503
    assert response.json()["status"] == "down"
