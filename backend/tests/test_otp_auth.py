from datetime import timedelta
import json

import pytest
from sqlalchemy import select

from app import email_sender
from app.config import get_settings
from app.db import SessionLocal
from app.models import EmailOtp, User, utcnow


@pytest.fixture()
def captured_otps(monkeypatch):
    sent: list[tuple[str, str, int]] = []

    def fake_send(to_email: str, code: str, ttl_minutes: int) -> None:
        sent.append((to_email, code, ttl_minutes))

    monkeypatch.setattr(email_sender, "send_otp_email", fake_send)
    return sent


@pytest.fixture()
def reset_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_meta_exposes_otp_enabled(client):
    r = client.get("/meta")
    assert r.status_code == 200
    assert r.json()["otp_enabled"] is True


def test_otp_request_and_verify_creates_user_and_returns_token(client, captured_otps):
    r = client.post("/auth/otp/request", json={"email": "Aarav.Sharma@plaksha.edu.in"})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "expires_in_seconds": 600}
    assert len(captured_otps) == 1
    to_email, code, ttl = captured_otps[0]
    assert to_email == "aarav.sharma@plaksha.edu.in"
    assert len(code) == 6 and code.isdigit()
    assert ttl == 10

    with SessionLocal() as db:
        otp_row = db.scalars(select(EmailOtp).where(EmailOtp.email == to_email)).one()
        assert otp_row.code_hash != code
        assert len(otp_row.code_hash) == 64
        assert otp_row.used is False
        assert otp_row.attempts == 0

    vr = client.post("/auth/otp/verify", json={"email": "aarav.sharma@plaksha.edu.in", "code": code})
    assert vr.status_code == 200, vr.text
    body = vr.json()
    assert body["token"]
    assert body["user"]["email"] == "aarav.sharma@plaksha.edu.in"
    assert body["user"]["name"] == "Aarav Sharma"
    assert body["user"]["onboarded"] is False

    # Token works on authenticated endpoint
    me = client.get("/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "aarav.sharma@plaksha.edu.in"


def test_otp_reuse_rejected(client, captured_otps):
    client.post("/auth/otp/request", json={"email": "riya.k@plaksha.edu.in"})
    _, code, _ = captured_otps[0]

    r1 = client.post("/auth/otp/verify", json={"email": "riya.k@plaksha.edu.in", "code": code})
    assert r1.status_code == 200

    r2 = client.post("/auth/otp/verify", json={"email": "riya.k@plaksha.edu.in", "code": code})
    assert r2.status_code == 400
    assert r2.json()["detail"]["code"] == "OTP_INVALID"


def test_otp_new_request_invalidates_previous_code(client, captured_otps):
    client.post("/auth/otp/request", json={"email": "kabir@plaksha.edu.in"})
    _, first_code, _ = captured_otps[0]

    client.post("/auth/otp/request", json={"email": "kabir@plaksha.edu.in"})
    _, second_code, _ = captured_otps[1]

    # First code should be invalidated
    r_old = client.post("/auth/otp/verify", json={"email": "kabir@plaksha.edu.in", "code": first_code})
    if first_code != second_code:
        assert r_old.status_code == 400
        assert r_old.json()["detail"]["code"] == "OTP_INVALID"

    r_new = client.post("/auth/otp/verify", json={"email": "kabir@plaksha.edu.in", "code": second_code})
    assert r_new.status_code == 200


def test_otp_wrong_code_and_max_attempts(client, captured_otps):
    client.post("/auth/otp/request", json={"email": "meera@plaksha.edu.in"})
    _, real_code, _ = captured_otps[0]
    wrong_code = "000000" if real_code != "000000" else "999999"

    for i in range(5):
        r = client.post("/auth/otp/verify", json={"email": "meera@plaksha.edu.in", "code": wrong_code})
        assert r.status_code == 400, f"attempt {i + 1}: {r.text}"
        assert r.json()["detail"]["code"] == "OTP_INVALID"

    # 6th attempt even with the real code must fail because max 5 attempts invalidated it
    r_after = client.post("/auth/otp/verify", json={"email": "meera@plaksha.edu.in", "code": real_code})
    assert r_after.status_code == 400
    assert r_after.json()["detail"]["code"] == "OTP_INVALID"


def test_otp_expired_rejected(client, captured_otps):
    client.post("/auth/otp/request", json={"email": "dev@plaksha.edu.in"})
    _, code, _ = captured_otps[0]

    with SessionLocal() as db:
        otp_row = db.scalars(select(EmailOtp).where(EmailOtp.email == "dev@plaksha.edu.in")).one()
        otp_row.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()

    r = client.post("/auth/otp/verify", json={"email": "dev@plaksha.edu.in", "code": code})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "OTP_EXPIRED"


def test_otp_domain_check(client, captured_otps, monkeypatch, reset_settings_cache):
    r = client.post("/auth/otp/request", json={"email": "outsider@gmail.com"})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "WRONG_DOMAIN"
    assert captured_otps == []

    # When allowed_domain is "*" or empty, any valid email is allowed
    monkeypatch.setenv("ALLOWED_DOMAIN", "*")
    get_settings.cache_clear()
    r2 = client.post("/auth/otp/request", json={"email": "outsider@gmail.com"})
    assert r2.status_code == 200
    _, code, _ = captured_otps[0]
    r3 = client.post("/auth/otp/verify", json={"email": "outsider@gmail.com", "code": code})
    assert r3.status_code == 200
    assert r3.json()["user"]["email"] == "outsider@gmail.com"


def test_otp_unconfigured_email_returns_503(client, monkeypatch, reset_settings_cache):
    monkeypatch.setenv("RESEND_API_KEY", "")
    monkeypatch.setenv("SMTP_HOST", "")
    monkeypatch.setenv("SMTP_USER", "")
    monkeypatch.setenv("SMTP_PASSWORD", "")
    get_settings.cache_clear()

    r = client.post("/auth/otp/request", json={"email": "noor@plaksha.edu.in"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "EMAIL_NOT_CONFIGURED"

    with SessionLocal() as db:
        assert db.scalars(select(EmailOtp).where(EmailOtp.email == "noor@plaksha.edu.in")).first() is None


def test_otp_disabled_returns_404(client, monkeypatch, reset_settings_cache):
    monkeypatch.setenv("OTP_ENABLED", "false")
    get_settings.cache_clear()

    assert client.get("/meta").json()["otp_enabled"] is False
    assert client.post("/auth/otp/request", json={"email": "a@plaksha.edu.in"}).status_code == 404
    assert client.post("/auth/otp/verify", json={"email": "a@plaksha.edu.in", "code": "123456"}).status_code == 404


def test_email_sender_resend_and_smtp(monkeypatch, reset_settings_cache):
    # Test Resend path
    monkeypatch.setenv("RESEND_API_KEY", "re_test_123")
    monkeypatch.setenv("EMAIL_FROM", "TravelTrack <noreply@example.com>")
    get_settings.cache_clear()

    captured_req = {}

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=10):
        captured_req["url"] = req.full_url
        captured_req["auth"] = req.get_header("Authorization")
        captured_req["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResp()

    monkeypatch.setattr(email_sender.urllib.request, "urlopen", fake_urlopen)
    email_sender.send_otp_email("u@plaksha.edu.in", "654321", 10)
    assert captured_req["url"] == "https://api.resend.com/emails"
    assert captured_req["auth"] == "Bearer re_test_123"
    assert captured_req["body"]["to"] == ["u@plaksha.edu.in"]
    assert "654321" in captured_req["body"]["text"]

    # Test SMTP STARTTLS path
    monkeypatch.setenv("RESEND_API_KEY", "")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "bot@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    monkeypatch.setenv("EMAIL_FROM", "")
    get_settings.cache_clear()

    smtp_calls = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=10):
            smtp_calls["host"] = host
            smtp_calls["port"] = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            smtp_calls["ehlo"] = smtp_calls.get("ehlo", 0) + 1

        def starttls(self, context=None):
            smtp_calls["starttls"] = True

        def login(self, user, password):
            smtp_calls["login"] = (user, password)

        def send_message(self, msg):
            smtp_calls["to"] = msg["To"]
            smtp_calls["from"] = msg["From"]
            smtp_calls["subject"] = msg["Subject"]

    monkeypatch.setattr(email_sender.smtplib, "SMTP", FakeSMTP)
    email_sender.send_otp_email("u@plaksha.edu.in", "112233", 10)
    assert smtp_calls["host"] == "smtp.example.com"
    assert smtp_calls["port"] == 587
    assert smtp_calls["starttls"] is True
    assert smtp_calls["login"] == ("bot@example.com", "secret")
    assert smtp_calls["to"] == "u@plaksha.edu.in"
    assert "112233" in smtp_calls["subject"]
