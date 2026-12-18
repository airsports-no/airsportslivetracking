import functools
import logging

import requests
import urllib3
from django.conf import settings
from geopy.adapters import RequestsAdapter
from geopy.exc import (
    GeocoderAuthenticationFailure,
    GeocoderInsufficientPrivileges,
    GeocoderQueryError,
    GeocoderQuotaExceeded,
    GeocoderServiceError,
)
from geopy.geocoders import Nominatim

logger = logging.getLogger(__name__)

# Returned instead of a live reverse-geocode lookup while running the test suite.
UNIT_TESTING_COUNTRY_CODE = "no"

# Seconds to wait for Nominatim to answer. geopy's own default is one second, which the public
# Nominatim server regularly exceeds. requests applies it once to connecting and once to waiting for the answer.
NOMINATIM_TIMEOUT_SECONDS = 3.5

# The organiser's request waits for the lookup, so its total time is bounded: geopy's RequestsAdapter would retry a
# failed connection twice by itself (max_retries=2), so that is switched off and _reverse_geocode does the one retry.
# Worst case: 2 attempts x (3.5 s to connect + 3.5 s to answer) = about 14 s, plus DNS resolution.
NOMINATIM_ADAPTER_FACTORY = functools.partial(RequestsAdapter, max_retries=0)

# Shown to the user when the lookup service is down or slow; the same request may well work in a moment.
COUNTRY_LOOKUP_UNAVAILABLE_MESSAGE = (
    "The contest's country could not be looked up right now (the address lookup service did not answer). "
    "Please try again in a moment."
)

# Errors in geopy's service family that a retry cannot fix: a rejected query (HTTP 400) or a refused client (401,
# 403) is a bug or a misconfiguration. They are neither retried nor reported as "try again in a moment".
_PERMANENT_LOOKUP_ERRORS = (
    GeocoderQueryError,
    GeocoderAuthenticationFailure,
    GeocoderInsufficientPrivileges,
)

# Errors that mean the lookup service did not give an answer, not that the location has no country. geopy wraps
# its adapters' connection errors in GeocoderUnavailable, but the raw requests and urllib3 errors are listed too
# in case one gets through.
_TRANSIENT_LOOKUP_ERRORS = (
    GeocoderServiceError,
    requests.exceptions.RequestException,
    urllib3.exceptions.HTTPError,
    ConnectionError,
    TimeoutError,
)


class CountryNotFoundException(Exception):
    pass


class CountryLookupUnavailable(Exception):
    """The reverse-geocoding service did not answer (timeout, outage, rate limit); retrying later may succeed."""


def _make_geolocator() -> Nominatim:
    return Nominatim(
        user_agent="airsports.no", timeout=NOMINATIM_TIMEOUT_SECONDS, adapter_factory=NOMINATIM_ADAPTER_FACTORY
    )


def _reverse_geocode(latitude: float, longitude: float):
    geolocator = _make_geolocator()
    try:
        return geolocator.reverse(f"{latitude}, {longitude}")
    except _PERMANENT_LOOKUP_ERRORS:
        raise
    except GeocoderQuotaExceeded:
        # Retrying straight away against a rate limit only makes it worse
        raise
    except _TRANSIENT_LOOKUP_ERRORS:
        logger.info(f"Country lookup for {latitude}, {longitude} failed, retrying once")
        return geolocator.reverse(f"{latitude}, {longitude}")


def get_country_code_from_location(latitude: float, longitude: float):
    if settings.IS_UNIT_TESTING:
        # Contest creation reverse-geocodes through Nominatim, which is rate limited to
        # roughly one request per second and is the slowest and flakiest thing in the
        # suite. No test asserts on the resolved country.
        return UNIT_TESTING_COUNTRY_CODE
    try:
        location = _reverse_geocode(latitude, longitude)
        return location.raw["address"]["country_code"]
    except (AttributeError, KeyError) as e:
        logger.warning(f"Failed fetching country for location {latitude}, {longitude}")
        raise CountryNotFoundException(e)
    except _PERMANENT_LOOKUP_ERRORS:
        logger.warning(f"Country lookup refused the request for location {latitude}, {longitude}")
        raise
    except _TRANSIENT_LOOKUP_ERRORS as e:
        logger.warning(f"Country lookup service unavailable for location {latitude}, {longitude}: {e!r}")
        raise CountryLookupUnavailable(str(e)) from e
    except Exception:
        logger.warning(f"Unexpected error when failed fetching country for location {latitude}, {longitude}")
        raise
