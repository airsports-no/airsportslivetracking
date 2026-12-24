import pytest
from django.core.exceptions import ImproperlyConfigured

from live_tracking_map.settings_checks import DEVELOPMENT_SECRET_KEY, check_production_secret_key


@pytest.mark.parametrize("secret_key", [None, "", "   ", DEVELOPMENT_SECRET_KEY])
def test_production_refuses_missing_or_public_secret_key(secret_key):
    with pytest.raises(ImproperlyConfigured):
        check_production_secret_key(secret_key, production=True)


def test_production_accepts_its_own_secret_key():
    check_production_secret_key("a-production-key-that-is-not-the-default", production=True)


@pytest.mark.parametrize("secret_key", [None, "", DEVELOPMENT_SECRET_KEY])
def test_development_accepts_any_secret_key(secret_key):
    check_production_secret_key(secret_key, production=False)
