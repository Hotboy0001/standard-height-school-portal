"""Local development settings. Production uses school.settings_production."""
from .settings_base import *
from django.core.management.utils import get_random_secret_key

DATA_DIR.mkdir(parents=True, exist_ok=True)
secret_file = DATA_DIR / "secret.key"
if not secret_file.exists():
    try:
        with secret_file.open("x", encoding="ascii") as handle:
            handle.write(get_random_secret_key())
    except FileExistsError:
        pass
SECRET_KEY = secret_file.read_text(encoding="ascii")
