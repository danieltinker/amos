"""Portal sign-in code delivery outside the test environment (spec §9).

First version: nothing is delivered. The staff-access package implements email delivery
over SMTP. The API never returns a code outside `TIK_ENV=test`.
"""


def available(settings) -> bool:
    """True when a delivery channel is configured (SMTP host and sender)."""
    return settings.smtp_configured


def deliver_code(settings, contact, code: str) -> bool:
    """Send `code` to the contact. Returns False when nothing was sent.

    Not implemented yet: always False, so the portal stays unusable outside test until
    the staff-access package lands.
    """
    return False
