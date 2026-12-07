"""
What an address that already has an account is sent when somebody signs up with it. The signup page answers the same
whether or not the address is registered, so this e-mail is how a person who forgot their account finds out.
"""

import hashlib
import logging
import uuid
from typing import Optional

import html2text
from django.core.cache import caches
from django.core.mail import send_mail
from django.template import Context, Template

from display.utilities.email_templates import EMAIL_SIGNATURE
from display.utilities.welcome_emails import FOOTER, HEADER

logger = logging.getLogger(__name__)

ACCOUNT_EXISTS = "account_exists"
FINISH_SETUP = "finish_setup"
# At most one such e-mail per address in this time, so signing up with somebody's address cannot be used to flood them.
NOTICE_INTERVAL_SECONDS = 24 * 3600

_BUTTON = 'style="padding:10px 18px;background:#4f55c7;color:#ffffff;border-radius:6px;text-decoration:none;font-weight:bold;"'
_HEADING = 'style="margin:0 0 12px;font-size:22px;color:#2b2f77;"'

ACCOUNT_EXISTS_EMAIL = f"""
<h1 {_HEADING}>You already have an account</h1>

<p>Someone, probably you, tried to sign up at Air Sports Live Tracking with this e-mail address. You already have an account,
so no new one was made.</p>

<p style="margin:22px 0;"><a href="{{{{ login_url }}}}" {_BUTTON}>Sign in</a></p>

<p>If you have forgotten your password, you can <a href="{{{{ reset_url }}}}">reset it</a>. If it was not you, you can ignore this
e-mail: nothing has changed on your account.</p>
"""

FINISH_SETUP_EMAIL = f"""
<h1 {_HEADING}>Finish setting up your account</h1>

<p>Someone, probably you, signed up at Air Sports Live Tracking with this e-mail address. To finish and start using the
account, choose your password with the link below. Choosing it also confirms that this address is yours. The account
cannot be used before that.</p>

<p style="margin:22px 0;"><a href="{{{{ reset_url }}}}" {_BUTTON}>Choose a password</a></p>

<p>If it was not you, you can ignore this e-mail.</p>
"""


def notice_cache_key(email: str) -> str:
    """The address itself is never part of a cache key: only a hash of it."""
    return "signup-notice:" + hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _cache():
    """Not the default cache: the tracker-processor clears that on every start, which would end the 24 hours early."""
    return caches["durable"]


def claim_notice(email: str) -> Optional[str]:
    """A token the first time within the interval for this address (and records it), None after that."""
    token = uuid.uuid4().hex
    return token if _cache().add(notice_cache_key(email), token, NOTICE_INTERVAL_SECONDS) else None


def release_notice(email: str, token: str) -> None:
    """Gives back a claim this attempt made, when its mail was definitely not queued. Another attempt's claim stays."""
    key = notice_cache_key(email)
    if _cache().get(key) == token:
        _cache().delete(key)


def send_signup_notice(email: str, kind: str, login_url: str, reset_url: str) -> None:
    """reset_url: for finish_setup the one-time link for choosing a password, otherwise the site's reset page."""
    if kind == FINISH_SETUP:
        subject = "Finish setting up your Air Sports Live Tracking account"
        body = FINISH_SETUP_EMAIL
    else:
        subject = "You already have an account at Air Sports Live Tracking"
        body = ACCOUNT_EXISTS_EMAIL
    html = Template(HEADER + body + EMAIL_SIGNATURE + FOOTER).render(
        Context({"login_url": login_url, "reset_url": reset_url})
    )
    converter = html2text.HTML2Text()
    converter.ignore_images = True
    send_mail(subject, converter.handle(html), None, recipient_list=[email], html_message=html)
