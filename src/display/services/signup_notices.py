"""
What an address that already has an account is sent when somebody signs up with it. The signup page answers the same
whether or not the address is registered, so this e-mail is how a person who forgot their account finds out.
"""

import hashlib
import logging

import html2text
from django.core.cache import cache
from django.core.mail import send_mail
from django.template import Context, Template

from display.utilities.email_templates import EMAIL_SIGNATURE
from display.utilities.welcome_emails import FOOTER, HEADER

logger = logging.getLogger(__name__)

ACCOUNT_EXISTS = "account_exists"
VERIFY_AGAIN = "verify_again"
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

VERIFY_AGAIN_EMAIL = f"""
<h1 {_HEADING}>Verify your e-mail address</h1>

<p>Someone, probably you, tried to sign up at Air Sports Live Tracking with this e-mail address. The address has not been
verified yet. Follow the link to verify it and activate the account.</p>

<p style="margin:22px 0;"><a href="{{{{ verify_url }}}}" {_BUTTON}>Verify the address</a></p>

<p>If you have forgotten your password, you can <a href="{{{{ reset_url }}}}">reset it</a>. If it was not you, you can ignore this
e-mail.</p>
"""


def notice_cache_key(email: str) -> str:
    """The address itself is never part of a cache key: only a hash of it."""
    return "signup-notice:" + hashlib.sha256(email.strip().lower().encode()).hexdigest()


def claim_notice(email: str) -> bool:
    """True the first time within the interval for this address (and records it), False after that."""
    return bool(cache.add(notice_cache_key(email), 1, NOTICE_INTERVAL_SECONDS))


def send_signup_notice(email: str, kind: str, login_url: str, reset_url: str, verify_url: str = "") -> None:
    if kind == VERIFY_AGAIN:
        subject = "Verify your e-mail address for Air Sports Live Tracking"
        body = VERIFY_AGAIN_EMAIL
    else:
        subject = "You already have an account at Air Sports Live Tracking"
        body = ACCOUNT_EXISTS_EMAIL
    html = Template(HEADER + body + EMAIL_SIGNATURE + FOOTER).render(
        Context({"login_url": login_url, "reset_url": reset_url, "verify_url": verify_url})
    )
    converter = html2text.HTML2Text()
    converter.ignore_images = True
    send_mail(subject, converter.handle(html), None, recipient_list=[email], html_message=html)
