# umclique

CRM, automação de WhatsApp, marketing e atendimento ao cliente — plataforma SaaS multiempresa para Angola.

Documentação de produto e técnica na pasta [`docs/`](docs/) e no [`PRD.md`](PRD.md).
- Teste manual da aplicação: [`docs/TESTING_GUIDE.md`](docs/TESTING_GUIDE.md)
- Teste da API REST: [`docs/API_TESTING.md`](docs/API_TESTING.md)

## Stack

Python 3.13 · Django 5.2 LTS · Django REST Framework · PostgreSQL 16 + pgvector · Redis · Celery · Docker · Easypanel

## Requisitos

- Docker com Docker Compose
- Python 3.13 (para correr fora do Docker)

## Arranque rápido (Docker)

```bash
cp .env.example .env
docker compose up -d db redis
docker compose up -d
docker compose exec web python manage.py migrate
docker compose exec web python manage.py seed_roles
docker compose exec web python manage.py seed_plans
```

- Aplicação: http://localhost:8000
- Health check: http://localhost:8000/health/
- Emails capturados (Mailhog): http://localhost:8025

## Arranque sem Docker (apenas a aplicação no host)

A base de dados e o Redis correm sempre em Docker:

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements/development.txt
python manage.py migrate
python manage.py runserver
```

## Testes e lint

```bash
cd backend
ruff check .
pytest
```

Os testes precisam do PostgreSQL e do Redis a correr (`docker compose up -d db redis`).

Corre o `ruff` no host ou no CI, não dentro dos contentores do Compose no Windows: a montagem do volume marca todos os ficheiros como executáveis e o ruff acusa `EXE002` em todos eles.

## Ambientes

| Ambiente | Settings | Uso |
|---|---|---|
| Development | `config.settings.development` | Local |
| Staging | `config.settings.staging` | Validação antes de produção |
| Production | `config.settings.production` | Clientes reais |

A selecção faz-se pela variável `DJANGO_SETTINGS_MODULE`. Todas as variáveis estão listadas em [`.env.example`](.env.example) e descritas em [`docs/TECH_DECISIONS.md`](docs/TECH_DECISIONS.md).

## Estrutura

```
backend/
  config/          settings, urls, celery
  apps/            apps Django por módulo (core, tenants, crm, inbox, ...)
  tests/           testes pytest
  requirements/    base / development / production
docs/              decisões técnicas, design de dados, API, permissões, pagamentos, riscos
infrastructure/    Dockerfile e configuração de deploy
```
