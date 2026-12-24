"""Configuração comum a todos os ambientes (TECH_DECISIONS.md — Parte 2).

Cada ambiente herda deste ficheiro e sobrescreve apenas o que difere:
development.py · staging.py · production.py · testing.py
"""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # backend/
ROOT_DIR = BASE_DIR.parent  # raiz do repositório

env = environ.Env()
# Variáveis já definidas no processo (Docker, Easypanel, CI) têm prioridade
# sobre o ficheiro `.env` local.
environ.Env.read_env(str(ROOT_DIR / ".env"), overwrite=False)

# Segurança
SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
INTERNAL_IPS = env.list("DJANGO_INTERNAL_IPS", default=[])

# Aplicação
DJANGO_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]
THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework.authtoken",
]
# A ordem importa: tenants → accounts → organizations (dependências nessa ordem).
LOCAL_APPS = [
    "apps.core",
    "apps.tenants",
    "apps.accounts",
    "apps.organizations",
    "apps.notifications",
    "apps.crm",
    "apps.whatsapp",
    "apps.appointments",
    "apps.automation",
    "apps.knowledge",
    "apps.marketing",
    "apps.analytics",
    "apps.billing",
    "apps.platform_admin",
    "apps.customer_success",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# Utilizador personalizado — login por email (DATABASE_DESIGN.md §3)
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:home"
LOGOUT_REDIRECT_URL = "accounts:login"

# Passwords (PRD 5.2) — validadores padrão do Django, sem dependências externas.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Limite de tentativas de login falhadas (por IP + email)
LOGIN_THROTTLE_ATTEMPTS = env.int("LOGIN_THROTTLE_ATTEMPTS", default=10)
LOGIN_THROTTLE_WINDOW_SECONDS = env.int("LOGIN_THROTTLE_WINDOW_SECONDS", default=900)

# Limite de registos públicos por IP (evita abuso do registo aberto)
SIGNUP_THROTTLE_ATTEMPTS = env.int("SIGNUP_THROTTLE_ATTEMPTS", default=10)
SIGNUP_THROTTLE_WINDOW_SECONDS = env.int("SIGNUP_THROTTLE_WINDOW_SECONDS", default=3600)

# Número de proxies em frente à aplicação (para identificar o IP real nos limites de pedidos).
# Vazio = usa REMOTE_ADDR directamente.
NUM_PROXIES = env.int("NUM_PROXIES", default=None)

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Contexto de tenant — logo depois de saber quem é o utilizador.
    "apps.organizations.middleware.TenantContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.organizations.context_processors.permissions",
            ],
        },
    },
]

# API REST (API_SPECIFICATION.md §1): token auth, erro num envelope único, paginação e
# limite de 100 pedidos/minuto por token.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.AnonRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {"user": "100/min", "anon": "100/min", "login": "10/min"},
    "DEFAULT_PAGINATION_CLASS": "apps.core.api.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "EXCEPTION_HANDLER": "apps.core.api.exceptions.error_envelope_handler",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Base de dados — PostgreSQL (psycopg 3)
DATABASES = {
    "default": {
        **env.db("DATABASE_URL"),
        "CONN_MAX_AGE": env.int("DB_CONN_MAX_AGE", default=60),
    }
}

# Cache e filas — Redis
REDIS_URL = env("REDIS_URL")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}

# Tarefas assíncronas — Celery (namespace CELERY_*)
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default=REDIS_URL)
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_ALWAYS_EAGER = False
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = env.int("CELERY_TASK_TIME_LIMIT", default=300)
CELERY_TASK_SOFT_TIME_LIMIT = env.int("CELERY_TASK_SOFT_TIME_LIMIT", default=280)
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BEAT_SCHEDULE = {
    "automation-scan-due-events": {
        "task": "automation.scan_due_events",
        "schedule": 300.0,
    },
    "appointments-scan-reminders": {
        "task": "appointments.scan_reminders",
        "schedule": 300.0,
    },
    "marketing-scan-scheduled-campaigns": {
        "task": "campaigns.scan_scheduled",
        "schedule": 60.0,
    },
    "billing-renew-subscriptions": {
        "task": "billing.renew_subscriptions",
        "schedule": 86400.0,
    },
}

# WhatsApp — credenciais dos canais cifradas em BD (DATABASE_DESIGN.md §5).
# Em produção definir WHATSAPP_ENCRYPTION_KEY (chave Fernet); sem ela é derivada de SECRET_KEY.
WHATSAPP_ENCRYPTION_KEY = env("WHATSAPP_ENCRYPTION_KEY", default="")
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
OPENAI_BASE_URL = env("OPENAI_BASE_URL", default="")
OLLAMA_BASE_URL = env("OLLAMA_BASE_URL", default="")
AI_PROVIDER_SIMULATE = env.bool("AI_PROVIDER_SIMULATE", default=False)
AI_HTTP_TIMEOUT = env.int("AI_HTTP_TIMEOUT", default=30)
# Google Calendar (OAuth 2.0). Em producao definir credenciais reais e
# GOOGLE_CALENDAR_SIMULATE=False; testes usam o adaptador simulado.
GOOGLE_OAUTH_CLIENT_ID = env("GOOGLE_OAUTH_CLIENT_ID", default="")
GOOGLE_OAUTH_CLIENT_SECRET = env("GOOGLE_OAUTH_CLIENT_SECRET", default="")
GOOGLE_OAUTH_REDIRECT_URI = env("GOOGLE_OAUTH_REDIRECT_URI", default="")
GOOGLE_CALENDAR_SIMULATE = env.bool(
    "GOOGLE_CALENDAR_SIMULATE", default=AI_PROVIDER_SIMULATE
)
GOOGLE_CALENDAR_HTTP_TIMEOUT = env.int("GOOGLE_CALENDAR_HTTP_TIMEOUT", default=20)
# Meta WhatsApp Cloud API
META_APP_SECRET = env("META_APP_SECRET", default="")
META_WEBHOOK_VERIFY_TOKEN = env("META_WEBHOOK_VERIFY_TOKEN", default="")
META_ACCESS_TOKEN = env("META_ACCESS_TOKEN", default="")
META_GRAPH_API_VERSION = env("META_GRAPH_API_VERSION", default="v21.0")
# Evolution API (opcional)
EVOLUTION_API_URL = env("EVOLUTION_API_URL", default="")
EVOLUTION_API_KEY = env("EVOLUTION_API_KEY", default="")
# Janela de atendimento para mensagens livres (horas) e timeout HTTP dos provedores.
WHATSAPP_SERVICE_WINDOW_HOURS = env.int("WHATSAPP_SERVICE_WINDOW_HOURS", default=24)
WHATSAPP_HTTP_TIMEOUT = env.int("WHATSAPP_HTTP_TIMEOUT", default=10)

# Appointments — regras de lembrete configuráveis (janela em horas e canais).
APPOINTMENT_REMINDER_HOURS_BEFORE = env.int("APPOINTMENT_REMINDER_HOURS_BEFORE", default=24)
APPOINTMENT_REMINDER_CHANNELS = env.list(
    "APPOINTMENT_REMINDER_CHANNELS", default=["whatsapp", "email"]
)
APPOINTMENT_REMINDER_TEMPLATE_NAME = env("APPOINTMENT_REMINDER_TEMPLATE_NAME", default="")

# Internacionalização
TIME_ZONE = env("DJANGO_TIME_ZONE", default="Africa/Luanda")
LANGUAGE_CODE = "pt"
USE_I18N = True
USE_TZ = True
CELERY_TIMEZONE = TIME_ZONE

# Ficheiros estáticos e media
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
KNOWLEDGE_MAX_UPLOAD_BYTES = env.int("KNOWLEDGE_MAX_UPLOAD_BYTES", default=10 * 1024 * 1024)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Email — backend SMTP com provedor trocável por variáveis de ambiente (TD-04)
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=1025)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=False)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@bomclique.com")
PUBLIC_BASE_URL = env("PUBLIC_BASE_URL", default="").rstrip("/")

# Logging estruturado (PRD 5.5). A produção troca o formatter para JSON.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "console": {
            "format": "{levelname} {asctime} {name} {module} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "console"},
    },
    "root": {
        "handlers": ["console"],
        "level": env("DJANGO_LOG_LEVEL", default="INFO"),
    },
    "loggers": {
        "django.request": {"level": "ERROR"},
        "django.server": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
