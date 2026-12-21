# umclique — imagem única para web, worker e scheduler (PRD 9.2).
# Contexto de build: raiz do repositório.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production

WORKDIR /app

RUN groupadd --gid 1000 umclique && useradd --uid 1000 --gid umclique --create-home umclique

COPY backend/requirements/ requirements/
ARG REQUIREMENTS=production.txt
RUN pip install --no-cache-dir -r requirements/${REQUIREMENTS}

COPY backend/ .

# Entrypoint: migrações, collectstatic, seeds e superadmin opcional no arranque.
COPY infrastructure/docker/entrypoint.sh /usr/local/bin/entrypoint.sh

RUN mkdir -p staticfiles media \
    && chmod +x /usr/local/bin/entrypoint.sh \
    && find /app -type f -exec chmod 644 {} + \
    && find /app -type d -exec chmod 755 {} + \
    && chown -R umclique:umclique /app

USER umclique

EXPOSE 8000

ENTRYPOINT ["entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
