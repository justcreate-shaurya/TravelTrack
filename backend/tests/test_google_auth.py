import time
import uuid
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import func, select

from app import auth, email_sender
from app.db import SessionLocal
from app.models import User

CLIENT = "11111111-2222-3333-4444-555555555555.apps.googleusercontent.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_id_token(**overrides) -> str:
    now = int(time.time())
    claims = {
        "aud": CLIENT,
        "iss": "https://accounts.google.com",
        "sub": "google-sub-123",
        "iat": now,
        "exp": now + 3600,
        "nonce": "nonce-123456",
        "email": "Avnet.Singh@plaksha.edu.in",
        "email_verified": True,
        "name": "Avnet Singh",
        "picture": "https://lh3.googleusercontent.com/a/avatar",
        **overrides,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "test"})


@pytest.fixture(autouse=True)
def fake_google(monkeypatch):
    stub = SimpleNamespace(get_signing_key_from_jwt=lambda _t: SimpleNamespace(key=KEY.public_key()))
    monkeypatch.setattr(auth, "_google_jwks", lambda: stub)

    state = {"token": make_id_token(), "status": 200}

    def fake_post(url, data=None, timeout=None):
        assert url == "https://oauth2.googleapis.com/token"
        assert data["grant_type"] == "authorization_code"
        assert data["client_id"] == CLIENT
        assert data["client_secret"] == "test-google-client-secret"
        return httpx.Response(state["status"], json={"id_token": state["token"]})

    monkeypatch.setattr(httpx, "post", fake_post)
    return state


def _payload(nonce: str = "nonce-123456") -> dict:
    return {
        "code": "auth-code-123",
        "code_verifier": "verifier-123",
        "redirect_uri": "http://localhost:3000/auth/callback",
        "nonce": nonce,
    }


def test_endpoint_signs_in_and_creates_user(client):
    r = client.post("/auth/google", json=_payload())
    assert r.status_code == 200, r.text
    user = r.json()["user"]
    assert user["email"] == "avnet.singh@plaksha.edu.in"
    assert user["name"] == "Avnet Singh"
    assert user["avatar_url"] == "https://lh3.googleusercontent.com/a/avatar"
    assert user["onboarded"] is False


def test_accepts_bare_accounts_google_issuer(client, fake_google):
    fake_google["token"] = make_id_token(iss="accounts.google.com")
    r = client.post("/auth/google", json=_payload())
    assert r.status_code == 200, r.text


def test_meta_exposes_google_client_id(client):
    m = client.get("/meta").json()
    assert m["google_client_id"] == CLIENT
    assert "ms_client_id" not in m
    assert "ms_tenant" not in m


@pytest.mark.parametrize(
    "overrides,nonce,code",
    [
        ({"email": "someone@gmail.com"}, "nonce-123456", "WRONG_DOMAIN"),
        ({"email_verified": False}, "nonce-123456", "EMAIL_NOT_VERIFIED"),
        ({"email_verified": None}, "nonce-123456", "EMAIL_NOT_VERIFIED"),
        ({"aud": "some-other-app"}, "nonce-123456", "BAD_GOOGLE_TOKEN"),
        ({"iss": "https://evil.example.com"}, "nonce-123456", "BAD_GOOGLE_TOKEN"),
        ({"exp": int(time.time()) - 600}, "nonce-123456", "BAD_GOOGLE_TOKEN"),
        ({}, "different-nonce", "BAD_GOOGLE_TOKEN"),
    ],
)
def test_rejections(client, fake_google, overrides, nonce, code):
    fake_google["token"] = make_id_token(**overrides)
    r = client.post("/auth/google", json=_payload(nonce=nonce))
    assert r.status_code in (401, 403)
    assert r.json()["detail"]["code"] == code


def test_otp_to_oauth_merge_preserves_identity_and_profile(client, fake_google, monkeypatch):
    sent = {}

    def capture(email, code, ttl):
        sent["code"] = code

    monkeypatch.setattr(email_sender, "send_otp_email", capture)

    r = client.post("/auth/otp/request", json={"email": "avnet.singh@plaksha.edu.in"})
    assert r.status_code == 200, r.text
    r = client.post("/auth/otp/verify", json={"email": "avnet.singh@plaksha.edu.in", "code": sent["code"]})
    assert r.status_code == 200, r.text
    otp_token = r.json()["token"]
    otp_user_id = r.json()["user"]["id"]

    otp_headers = {"Authorization": f"Bearer {otp_token}"}
    r = client.patch(
        "/me",
        json={
            "name": "Custom Profile Name",
            "phone": "9876543210",
            "batch": "2028",
            "upi_id": "avnet@okicici",
        },
        headers=otp_headers,
    )
    assert r.status_code == 200, r.text

    fake_google["token"] = make_id_token(
        sub="google-sub-merge",
        email="  Avnet.Singh@Plaksha.EDU.IN  ",
        name="Google Display Name",
        picture="https://lh3.googleusercontent.com/a/merged",
    )
    r = client.post("/auth/google", json=_payload())
    assert r.status_code == 200, r.text
    oauth_token = r.json()["token"]
    oauth_user = r.json()["user"]

    assert oauth_user["id"] == otp_user_id
    assert oauth_user["name"] == "Custom Profile Name"
    assert oauth_user["phone"] == "919876543210"
    assert oauth_user["batch"] == "2028"
    assert oauth_user["upi_id"] == "avnet@okicici"
    assert oauth_user["avatar_url"] == "https://lh3.googleusercontent.com/a/merged"

    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(User))
        assert count == 1
        db_user = db.get(User, uuid.UUID(oauth_user["id"]))
        assert db_user is not None
        assert db_user.oauth_provider == "google"
        assert db_user.oauth_subject == "google-sub-merge"

    r_otp_me = client.get("/me", headers=otp_headers)
    r_oauth_me = client.get("/me", headers={"Authorization": f"Bearer {oauth_token}"})
    assert r_otp_me.status_code == 200
    assert r_oauth_me.status_code == 200
    assert r_otp_me.json()["id"] == otp_user_id
    assert r_oauth_me.json()["id"] == otp_user_id
