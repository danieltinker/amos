"""Portal sign-in code delivery outside the test environment (spec §9).

The code is sent by email over SMTP with TLS when SMTP is configured and the contact has an
email address. The code is never returned by the API and never logged. In the test
environment the API shows the code in the test outbox instead and this module is not used.
"""
from email.message import EmailMessage
import logging
import smtplib
import ssl

logger = logging.getLogger(__name__)

SUBJECT = 'קוד כניסה לתיק'
BODY = ('שלום,\n\n'
        'קוד הכניסה שלך לאזור הלקוחות של המשרד הוא: {code}\n'
        'הקוד תקף ל-5 דקות ואפשר להשתמש בו פעם אחת.\n\n'
        'אם לא ביקשת קוד, אפשר להתעלם מההודעה הזו. אנשי המשרד לעולם לא יבקשו ממך את הקוד.\n')
SMTP_TIMEOUT = 15
IMPLICIT_TLS_PORT = 465


def available(settings) -> bool:
    """True when a delivery channel is configured (SMTP host and sender)."""
    return settings.smtp_configured


def build_message(settings, recipient: str, code: str) -> EmailMessage:
    message = EmailMessage()
    message['Subject'] = SUBJECT
    message['From'] = settings.smtp_from
    message['To'] = recipient
    message.set_content(BODY.format(code=code))
    return message


def _connect(settings, context):
    """Port 465: TLS from the first byte. Any other port: STARTTLS, which is required."""
    if settings.smtp_port == IMPLICIT_TLS_PORT:
        return smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT, context=context)
    server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT)
    server.starttls(context=context)
    return server


def deliver_code(settings, contact, code: str, *, connect=None) -> bool:
    """Send `code` to the contact's email. Returns False when nothing was sent.

    `connect(settings, context)` returns an SMTP-like object; tests pass a fake one.
    """
    recipient = (getattr(contact, 'email', None) or '').strip()
    if not available(settings) or not recipient:
        return False
    context = ssl.create_default_context()
    opener = connect or _connect
    try:
        server = opener(settings, context)
        try:
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(build_message(settings, recipient, code))
        finally:
            server.quit()
    except (smtplib.SMTPException, OSError) as problem:
        # Neither the code nor the address is logged.
        logger.warning('Portal sign-in code email failed (%s)', type(problem).__name__)
        return False
    logger.info('Portal sign-in code email sent')
    return True
