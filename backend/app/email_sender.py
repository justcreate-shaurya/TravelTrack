import json
import logging
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import parseaddr

from .config import get_settings
from .errors import fail

log = logging.getLogger(__name__)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
RESEND_URL = "https://api.resend.com/emails"


def _send_via_webhook(
    webhook_url: str,
    secret: str,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> None:
    payload = json.dumps(
        {
            "secret": secret,
            "to": to_email,
            "subject": subject,
            "text": text_body,
            "html": html_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "TravelTrack/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            if resp.status >= 400:
                fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")
            if raw.strip().startswith("{"):
                data = json.loads(raw)
                if data.get("ok") is False:
                    log.error("Email webhook rejected request: %s", data.get("error"))
                    fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, json.JSONDecodeError) as exc:
        log.exception("Webhook email send failed: %s", exc)
        fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")


def _send_via_brevo(api_key: str, from_addr: str, to_email: str, subject: str, text_body: str, html_body: str) -> None:
    name, email = parseaddr(from_addr)
    sender = {"email": email or from_addr}
    if name:
        sender["name"] = name
    payload = json.dumps(
        {
            "sender": sender,
            "to": [{"email": to_email}],
            "subject": subject,
            "textContent": text_body,
            "htmlContent": html_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        BREVO_URL,
        data=payload,
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "TravelTrack/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status >= 400:
                fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
        log.exception("Brevo email send failed: %s", exc)
        fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")


def _send_via_resend(api_key: str, from_addr: str, to_email: str, subject: str, text_body: str, html_body: str) -> None:
    payload = json.dumps(
        {
            "from": from_addr,
            "to": [to_email],
            "subject": subject,
            "text": text_body,
            "html": html_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        RESEND_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "TravelTrack/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status >= 400:
                fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
        log.exception("Resend email send failed: %s", exc)
        fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")


def _send_via_smtp(
    host: str,
    port: int,
    user: str,
    password: str,
    from_addr: str,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> None:
    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    try:
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(user, password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        log.exception("SMTP email send failed: %s", exc)
        fail(502, "EMAIL_SEND_FAILED", "Couldn't send the login code email, try again")


def send_email(to_email: str, subject: str, text_body: str, html_body: str) -> None:
    s = get_settings()

    if s.email_webhook_url.strip():
        _send_via_webhook(
            s.email_webhook_url.strip(),
            s.email_webhook_secret,
            to_email,
            subject,
            text_body,
            html_body,
        )
        return

    if s.brevo_api_key.strip():
        from_addr = s.email_from.strip() or s.smtp_user.strip()
        if not from_addr:
            fail(503, "EMAIL_NOT_CONFIGURED", "EMAIL_FROM must be set when using Brevo")
        _send_via_brevo(s.brevo_api_key.strip(), from_addr, to_email, subject, text_body, html_body)
        return

    if s.resend_api_key.strip():
        from_addr = s.email_from.strip() or "TravelTrack <onboarding@resend.dev>"
        _send_via_resend(s.resend_api_key.strip(), from_addr, to_email, subject, text_body, html_body)
        return

    if s.smtp_host.strip() and s.smtp_user.strip() and s.smtp_password:
        from_addr = s.email_from.strip() or s.smtp_user.strip()
        _send_via_smtp(
            s.smtp_host.strip(),
            s.smtp_port,
            s.smtp_user.strip(),
            s.smtp_password,
            from_addr,
            to_email,
            subject,
            text_body,
            html_body,
        )
        return

    fail(503, "EMAIL_NOT_CONFIGURED", "Email login isn't configured on the server")


def send_email_best_effort(to_email: str, subject: str, text_body: str, html_body: str) -> bool:
    try:
        send_email(to_email, subject, text_body, html_body)
        return True
    except Exception as exc:
        log.warning("Best-effort email send failed to %s: %s", to_email, exc)
        return False


def send_otp_email(to_email: str, code: str, ttl_minutes: int) -> None:
    """Send a 6-digit login code via Resend API or SMTP STARTTLS."""
    subject = f"{code} is your TravelTrack login code"
    text_body = (
        f"Your TravelTrack login code is: {code}\n\n"
        f"It expires in {ttl_minutes} minutes. If you didn't request this, you can ignore this email."
    )
    html_body = (
        f"<p>Your TravelTrack login code is:</p>"
        f"<p style=\"font-size:24px;font-weight:700;letter-spacing:4px;margin:16px 0;\">{code}</p>"
        f"<p>It expires in {ttl_minutes} minutes. If you didn't request this, you can ignore this email.</p>"
    )
    send_email(to_email, subject, text_body, html_body)
