import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import httpx
import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .errors import fail
from .models import User

bearer = HTTPBearer(auto_error=False)
ALGO = "HS256"


def is_campus_email(email: str) -> bool:
    domain = get_settings().allowed_domain.lower().strip()
    if not domain or domain == "*":
        return "@" in email.strip()
    return email.lower().strip().endswith("@" + domain)


@lru_cache
def _google_jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(
        "https://www.googleapis.com/oauth2/v3/certs",
        cache_keys=True,
        lifespan=6 * 3600,
    )


def exchange_google_code_and_verify(
    code: str, code_verifier: str, redirect_uri: str, nonce: str
) -> dict:
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        fail(503, "GOOGLE_NOT_CONFIGURED", "Google sign-in isn't configured on the server")
    try:
        resp = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "code": code,
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=10.0,
        )
    except httpx.HTTPError:
        fail(502, "GOOGLE_TOKEN_EXCHANGE_FAILED", "Could not reach Google, try again")

    if resp.status_code != 200:
        fail(401, "BAD_GOOGLE_TOKEN", "Google sign-in failed, try again")

    id_token = resp.json().get("id_token")
    if not id_token:
        fail(401, "BAD_GOOGLE_TOKEN", "Google sign-in failed, try again")

    try:
        key = _google_jwks().get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=settings.google_client_id,
            options={"require": ["exp", "iat", "aud", "iss", "sub"]},
            leeway=60,
        )
    except (jwt.PyJWTError, KeyError, ValueError):
        fail(401, "BAD_GOOGLE_TOKEN", "Google sign-in failed, try again")

    if claims["iss"] not in ("https://accounts.google.com", "accounts.google.com"):
        fail(401, "BAD_GOOGLE_TOKEN", "Google sign-in failed, try again")
    if claims.get("nonce") != nonce:
        fail(401, "BAD_GOOGLE_TOKEN", "Sign-in expired, try again")
    if claims.get("email_verified") is not True:
        fail(403, "EMAIL_NOT_VERIFIED", "Verify your Google email first")

    email = (claims.get("email") or "").strip().lower()
    if not is_campus_email(email):
        fail(403, "WRONG_DOMAIN", f"Sign in with your @{settings.allowed_domain} account")

    return {
        "subject": claims["sub"],
        "email": email,
        "name": claims.get("name") or email.split("@")[0],
        "avatar": claims.get("picture"),
    }


def issue_token(user: User) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "hd": settings.allowed_domain,
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_ttl_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGO)


def decode_token(token: str) -> uuid.UUID:
    settings = get_settings()
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[ALGO])
        if claims.get("hd") != settings.allowed_domain or not is_campus_email(claims.get("email", "")):
            raise jwt.InvalidTokenError("domain")
        return uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        fail(401, "BAD_TOKEN", "Session expired, sign in again")


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        fail(401, "NO_TOKEN", "Sign in first")
    user = db.get(User, decode_token(creds.credentials))
    if user is None:
        fail(401, "BAD_TOKEN", "Session expired, sign in again")
    if user.is_banned:
        fail(403, "USER_BANNED", "Your account has been suspended")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        fail(403, "FORBIDDEN", "Admin access required")
    return user


def require_onboarded(user: User = Depends(get_current_user)) -> User:
    if not user.onboarded:
        fail(403, "ONBOARDING_REQUIRED", "Add your WhatsApp number first")
    return user
