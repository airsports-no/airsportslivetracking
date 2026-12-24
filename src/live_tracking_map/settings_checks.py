"""
Start-up checks for settings.py, kept in their own module so they can be tested without reloading the settings.
"""

from django.core.exceptions import ImproperlyConfigured

# The SECRET_KEY settings.py falls back to outside production. It is in a public repository, so it must never sign
# anything in production.
DEVELOPMENT_SECRET_KEY = "secret"


def check_production_secret_key(secret_key: str | None, production: bool) -> None:
    """
    Raises ImproperlyConfigured when running in production without a SECRET_KEY of its own: missing, empty or the
    public development default. Does nothing outside production.
    """
    if not production:
        return
    if not secret_key or not secret_key.strip():
        raise ImproperlyConfigured("SECRET_KEY must be set in production (the pw-secrets Secret in the Helm chart).")
    if secret_key == DEVELOPMENT_SECRET_KEY:
        raise ImproperlyConfigured(
            "SECRET_KEY is the public development default; production must set its own (helm value secretKey)."
        )
