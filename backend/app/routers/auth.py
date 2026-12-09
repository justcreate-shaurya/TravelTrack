import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import email_sender
from ..auth import exchange_google_code_and_verify, is_campus_email, issue_token
from ..config import get_settings
from ..db import get_db
from ..errors import fail
from ..models import EmailOtp, User, utcnow
from ..push import push_enabled
from ..schemas import (
    AuthOut,
    DevLoginIn,
    GoogleLoginIn,
    MeOut,
    MetaOut,
    OtpRequestIn,
    OtpRequestOut,
    OtpVerifyIn,
)

router = APIRouter(tags=["auth"])


def _update_existing_user(user: User, name: str, avatar: str | None) -> None:
    if user.is_banned:
        fail(403, "USER_BANNED", "Your account has been suspended")
    if not (user.name or "").strip():
        user.name = name
    if not user.avatar_url and avatar:
        user.avatar_url = avatar


def _upsert_user(db: Session, email: str, name: str, avatar: str | None) -> User:
    normalized = email.strip().lower()
    user = db.scalars(
        select(User).where(func.lower(func.trim(User.email)) == normalized)
    ).first()
    if user is None:
        user = User(email=normalized, name=name, avatar_url=avatar)
        db.add(user)
    else:
        _update_existing_user(user, name, avatar)
    db.commit()
    db.refresh(user)
    return user


def _resolve_oauth_user(
    db: Session,
    provider: str,
    subject: str,
    email: str,
    name: str,
    avatar: str | None,
) -> User:
    normalized = email.strip().lower()
    user = db.scalars(
        select(User).where(User.oauth_provider == provider, User.oauth_subject == subject)
    ).first()
    if user is None:
        user = db.scalars(
            select(User).where(func.lower(func.trim(User.email)) == normalized)
        ).first()
        if user is not None:
            _update_existing_user(user, name, avatar)
            user.oauth_provider = provider
            user.oauth_subject = subject
        else:
            user = User(
                email=normalized,
                name=name,
                avatar_url=avatar,
                oauth_provider=provider,
                oauth_subject=subject,
            )
            db.add(user)
    else:
        _update_existing_user(user, name, avatar)
    db.commit()
    db.refresh(user)
    return user


@router.get("/meta", response_model=MetaOut)
def meta():
    s = get_settings()
    return MetaOut(
        google_client_id=s.google_client_id,
        dev_login=s.dev_login,
        otp_enabled=s.otp_enabled,
        allowed_domain=s.allowed_domain,
        vapid_public_key=s.vapid_public_key if push_enabled() else "",
        match_grace_minutes=s.match_grace_minutes,
        match_radius_km=s.match_radius_km,
        booking_unlock_minutes=s.booking_unlock_minutes,
    )


@router.post("/auth/google", response_model=AuthOut)
def google_login(body: GoogleLoginIn, db: Session = Depends(get_db)):
    info = exchange_google_code_and_verify(
        body.code, body.code_verifier, body.redirect_uri, body.nonce
    )
    user = _resolve_oauth_user(
        db,
        "google",
        info["subject"],
        info["email"],
        info["name"],
        info["avatar"],
    )
    return AuthOut(token=issue_token(user), user=MeOut.model_validate(user))


@router.post("/auth/dev", response_model=AuthOut)
def dev_login(body: DevLoginIn, db: Session = Depends(get_db)):
    s = get_settings()
    if not s.dev_login:
        fail(404, "NOT_FOUND", "Not found")
    if not is_campus_email(body.email):
        fail(403, "WRONG_DOMAIN", f"Use an @{s.allowed_domain} address")
    local = body.email.split("@")[0]
    name = body.name or " ".join(p.capitalize() for p in local.replace("_", ".").split("."))
    user = _upsert_user(db, body.email, name, None)
    return AuthOut(token=issue_token(user), user=MeOut.model_validate(user))


OTP_MAX_ATTEMPTS = 5


def _hash_otp(email: str, code: str, secret: str) -> str:
    return hashlib.sha256(f"{secret}:{email}:{code}".encode("utf-8")).hexdigest()


def _name_from_email(email: str) -> str:
    local = email.split("@")[0]
    parts = [p.capitalize() for p in local.replace("_", ".").split(".") if p]
    return " ".join(parts) or local


@router.post("/auth/otp/request", response_model=OtpRequestOut)
def request_otp(body: OtpRequestIn, db: Session = Depends(get_db)):
    s = get_settings()
    if not s.otp_enabled:
        fail(404, "NOT_FOUND", "Not found")
    email = body.email.lower().strip()
    if not is_campus_email(email):
        fail(403, "WRONG_DOMAIN", f"Use an @{s.allowed_domain} address")
    existing = db.scalars(
        select(User).where(func.lower(func.trim(User.email)) == email)
    ).first()
    if existing is not None and existing.is_banned:
        fail(403, "USER_BANNED", "Your account has been suspended")

    code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = _hash_otp(email, code, s.jwt_secret)

    # Send before mutating DB so an unconfigured/failing email provider doesn't invalidate active OTPs.
    email_sender.send_otp_email(email, code, s.otp_ttl_minutes)

    db.execute(
        update(EmailOtp)
        .where(EmailOtp.email == email, EmailOtp.used.is_(False))
        .values(used=True)
    )
    db.add(
        EmailOtp(
            email=email,
            code_hash=code_hash,
            expires_at=utcnow() + timedelta(minutes=s.otp_ttl_minutes),
        )
    )
    db.commit()
    return OtpRequestOut(ok=True, expires_in_seconds=s.otp_ttl_minutes * 60)


@router.post("/auth/otp/verify", response_model=AuthOut)
def verify_otp(body: OtpVerifyIn, db: Session = Depends(get_db)):
    s = get_settings()
    if not s.otp_enabled:
        fail(404, "NOT_FOUND", "Not found")
    email = body.email.lower().strip()
    if not is_campus_email(email):
        fail(403, "WRONG_DOMAIN", f"Use an @{s.allowed_domain} address")
    existing = db.scalars(
        select(User).where(func.lower(func.trim(User.email)) == email)
    ).first()
    if existing is not None and existing.is_banned:
        fail(403, "USER_BANNED", "Your account has been suspended")

    otp = db.scalars(
        select(EmailOtp)
        .where(EmailOtp.email == email, EmailOtp.used.is_(False))
        .order_by(EmailOtp.created_at.desc())
    ).first()
    if otp is None:
        fail(400, "OTP_INVALID", "Invalid or expired code. Request a new one.")

    now = utcnow()
    if otp.expires_at <= now:
        otp.used = True
        db.commit()
        fail(400, "OTP_EXPIRED", "That code has expired. Request a new one.")

    if otp.attempts >= OTP_MAX_ATTEMPTS:
        otp.used = True
        db.commit()
        fail(429, "OTP_TOO_MANY_ATTEMPTS", "Too many failed attempts. Request a new code.")

    otp.attempts += 1
    expected_hash = _hash_otp(email, body.code, s.jwt_secret)
    if not hmac.compare_digest(otp.code_hash, expected_hash):
        if otp.attempts >= OTP_MAX_ATTEMPTS:
            otp.used = True
        db.commit()
        fail(400, "OTP_INVALID", "Incorrect code. Try again.")

    otp.used = True
    db.commit()

    user = _upsert_user(db, email, _name_from_email(email), None)
    return AuthOut(token=issue_token(user), user=MeOut.model_validate(user))
