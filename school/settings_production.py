"""Explicit HTTPS deployment settings. Required environment values fail closed."""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .settings_base import *

SECRET_KEY = os.environ.get("SHIS_SECRET_KEY", "")
host = os.environ.get("SHIS_PUBLIC_HOST", "")
data_path = os.environ.get("SHIS_DATA_DIR", "")
if len(SECRET_KEY) < 50 or not host or any(c in host for c in "/:* "):
    raise ImproperlyConfigured("Set a strong SHIS_SECRET_KEY and a hostname in SHIS_PUBLIC_HOST.")
if not data_path or not Path(data_path).is_absolute() or not Path(data_path).is_dir():
    raise ImproperlyConfigured("SHIS_DATA_DIR must be an existing absolute private directory.")
DEBUG = False
ALLOWED_HOSTS = [host]
CSRF_TRUSTED_ORIGINS = ["https://" + host]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = int(os.environ.get("SHIS_HSTS_SECONDS", "0"))
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# Enable only behind a gateway that strips and overwrites this header.
if os.environ.get("SHIS_TRUST_HTTPS_PROXY") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SHIS_TRUSTED_PROXY_IPS = ("127.0.0.1", "::1")
