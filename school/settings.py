import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("SHIS_DATA_DIR", BASE_DIR / "local"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
secret_file = DATA_DIR / "secret.key"
if not secret_file.exists():
    try:
        with secret_file.open("x", encoding="ascii") as handle:
            handle.write(get_random_secret_key())
    except FileExistsError:
        pass
SECRET_KEY = secret_file.read_text(encoding="ascii")
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "portal",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware", "portal.homework_middleware.HomeworkUploadLimitMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware", "django.contrib.messages.middleware.MessageMiddleware",
    "portal.guardian_views.FirstPasswordMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "school.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates",
              "DIRS": [BASE_DIR / "templates"], "APP_DIRS": True,
              "OPTIONS": {"context_processors": [
                  "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
                  "django.contrib.messages.context_processors.messages",
              ]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA_DIR / "school.sqlite3",
                         "OPTIONS": {"timeout": 5, "transaction_mode": "IMMEDIATE"}}}
AUTH_USER_MODEL = "portal.Account"
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation." + name} for name in
                            ("UserAttributeSimilarityValidator", "MinimumLengthValidator",
                             "CommonPasswordValidator", "NumericPasswordValidator")]
LOGIN_URL = "/sign-in/"
LOGIN_REDIRECT_URL = "/portal/"
LOGOUT_REDIRECT_URL = "/"
SESSION_COOKIE_HTTPONLY = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
TIME_ZONE = "Africa/Lagos"
USE_TZ = True
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = DATA_DIR / "staticfiles"
MEDIA_ROOT = DATA_DIR / "private"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# External announcement delivery is opt-in and requires verified zero-cost setup.
ANNOUNCEMENT_SITE_URL = os.environ.get("ANNOUNCEMENT_SITE_URL", "")
ANNOUNCEMENT_EMAIL_ENABLED = os.environ.get("ANNOUNCEMENT_EMAIL_ENABLED") == "1"
ANNOUNCEMENT_EMAIL_ZERO_COST_VERIFIED = os.environ.get("ANNOUNCEMENT_EMAIL_ZERO_COST_VERIFIED") == "1"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")
ANNOUNCEMENT_WHATSAPP_ENABLED = os.environ.get("ANNOUNCEMENT_WHATSAPP_ENABLED") == "1"
ANNOUNCEMENT_WHATSAPP_VERIFIED_UNTIL = os.environ.get("ANNOUNCEMENT_WHATSAPP_VERIFIED_UNTIL", "")
ANNOUNCEMENT_WHATSAPP_FREE_PREFIX = os.environ.get("ANNOUNCEMENT_WHATSAPP_FREE_PREFIX", "")
ANNOUNCEMENT_WHATSAPP_TOKEN = os.environ.get("ANNOUNCEMENT_WHATSAPP_TOKEN", "")
ANNOUNCEMENT_WHATSAPP_PHONE_ID = os.environ.get("ANNOUNCEMENT_WHATSAPP_PHONE_ID", "")
ANNOUNCEMENT_WHATSAPP_API_VERSION = os.environ.get("ANNOUNCEMENT_WHATSAPP_API_VERSION", "")
ANNOUNCEMENT_WHATSAPP_TEMPLATE = os.environ.get("ANNOUNCEMENT_WHATSAPP_TEMPLATE", "")
ANNOUNCEMENT_WHATSAPP_VERIFIED_TEMPLATE = os.environ.get("ANNOUNCEMENT_WHATSAPP_VERIFIED_TEMPLATE", "")
ANNOUNCEMENT_WHATSAPP_LANGUAGE = os.environ.get("ANNOUNCEMENT_WHATSAPP_LANGUAGE", "en")
