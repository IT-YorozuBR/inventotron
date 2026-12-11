import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_list(name, default=""):
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = os.getenv("DEBUG", "0") == "1"
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "*") or ["*"]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "django_htmx",
    "inventario",
    "estoque",
    "api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Tudo exige login; as exceções usam @login_not_required.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "inventario.historico.UsuarioAtualMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    # templates/admin/base_site.html personaliza o Django Admin (precisa vir antes do app admin).
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": os.getenv("POSTGRES_DB", "inventario"),
    "USER": os.getenv("POSTGRES_USER", "inventario"),
    "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
    "HOST": os.getenv("POSTGRES_HOST", "db"),
    "PORT": os.getenv("POSTGRES_PORT", "5432"),
    # Tolerância a erro de digitação na busca (0 a 1; menor = mais tolerante)
    "OPTIONS": {"options": "-c pg_trgm.word_similarity_threshold=0.45"},
}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "login"

LANGUAGE_CODE = "pt-br"
TIME_ZONE = os.getenv("TIME_ZONE", "America/Sao_Paulo")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

DADOS_DIR = Path(os.getenv("DADOS_DIR", BASE_DIR / "dados"))
ARQUIVOS_DIR = Path(os.getenv("ARQUIVOS_DIR", BASE_DIR / "arquivos"))
TAMANHO_MAXIMO_UPLOAD = 10 * 1024 * 1024
# Fotos de itens e anexos de notas do estoque. Ficam dentro de ARQUIVOS_DIR, que já tem volume
# e entra no backup. Servidos só por view com login (nunca pelo whitenoise).
MEDIA_ROOT = ARQUIVOS_DIR / "midia"
MEDIA_URL = "/midia/"

EMAIL_DOMINIO = os.getenv("EMAIL_DOMINIO", "yorozu.com.br")
# Domínios escritos nas planilhas que são convertidos para EMAIL_DOMINIO
EMAIL_DOMINIOS_ANTIGOS = ["yab", "yab.com.br", "yorozu", "yorozu.com.br"]

MONITOR_INTERVALO_MINUTOS = float(os.getenv("MONITOR_INTERVALO_MINUTOS") or 5)
MONITOR_CONCORRENCIA = int(os.getenv("MONITOR_CONCORRENCIA") or 30)
MONITOR_PORTAS = [int(p) for p in env_list("MONITOR_PORTAS", "445,135,3389")]
DNS_SUFFIX = os.getenv("DNS_SUFFIX", "").strip(". ")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
