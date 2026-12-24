"""Testes automatizados (pytest) — determinístico e sem serviços externos de email/IA."""
from .base import *

DEBUG = False
PUBLIC_BASE_URL = "http://testserver"

# O WhiteNoise serve estáticos com manifesto; nos testes não há `collectstatic`.
MIDDLEWARE = [m for m in MIDDLEWARE if m != "whitenoise.middleware.WhiteNoiseMiddleware"]

ALLOWED_HOSTS = ["testserver"]

# Email em memória; Celery executado de forma síncrona e a propagar erros.
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
MARKETING_CAMPAIGN_SIMULATE = True
AI_PROVIDER_SIMULATE = True
GOOGLE_CALENDAR_SIMULATE = True

# Hash de passwords rápido — só em testes.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
