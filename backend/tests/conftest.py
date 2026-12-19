import os

import pytest
from django.test import Client

# As settings de staging/produção recusam-se a arrancar sem estas variáveis
# (falhar cedo é intencional). Os testes que as importam precisam delas em
# qualquer ambiente — host local com `.env`, container Docker ou CI.
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "testserver")
os.environ.setdefault("DJANGO_CSRF_TRUSTED_ORIGINS", "https://testserver")


@pytest.fixture
def client() -> Client:
    return Client()
