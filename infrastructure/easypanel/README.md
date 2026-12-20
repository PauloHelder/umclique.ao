# Easypanel (umclique)

Criar 5 serviços:

1. **postgres** (PostgreSQL 16 / pgvector)
   - imagem: `pgvector/pgvector:pg16`
   - volume persistente para `/var/lib/postgresql/data`

2. **redis**
   - imagem: `redis:7-alpine`
   - volume opcional

3. **web** (Django/Gunicorn)
   - build Dockerfile: `infrastructure/docker/Dockerfile`
   - command: `gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3`
   - port: 8000
   - healthcheck: `/health/`
   - domínio + SSL

4. **worker** (Celery)
   - mesma imagem
   - command: `celery -A config worker -l info`

5. **beat** (Celery Beat)
   - mesma imagem
   - command: `celery -A config beat -l info --schedule /tmp/celerybeat-schedule`

Todos (web/worker/beat) partilham as mesmas variáveis de ambiente.
