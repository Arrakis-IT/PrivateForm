# =============================================================================
# PrivateForm - Auth Utilities
# =============================================================================
# Password hashing, JWT tokens, httpOnly cookies.
# =============================================================================

# PrivateForm - Privacy-first medical forms
# Copyright (C) 2026 Juan Manuel SUÁREZ - Arrakis IT Services
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# See LICENSE file for full terms.

import hashlib
import re
import secrets
from typing import Annotated
from datetime import datetime, timedelta, timezone
import jwt
from jwt.exceptions import InvalidTokenError
import bcrypt
from fastapi import Depends, Request, HTTPException
from fastapi.responses import Response
from sqlalchemy import delete, exists, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import Doctor, RevokedToken
from app.core.settings import settings

# Pre-computed dummy hash to prevent user enumeration via timing attacks.
# verify_password() is always called, even when the email doesn't exist.
# Random value at startup so no hardcoded credential is present in source code.
import os as _os
_DUMMY_HASH = bcrypt.hashpw(_os.urandom(32), bcrypt.gensalt()).decode()

def get_dummy_hash() -> str:
    """Returns a pre-computed dummy hash for timing-safe login checks."""
    return _DUMMY_HASH

# RFC 5322 practical subset — rejects the most common malformed inputs
_EMAIL_REGEX = re.compile(
    r'^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$'
)

def is_valid_email(email: str) -> bool:
    """
    Validates email format using a practical regex.
    Does not perform DNS/MX lookup — format only.
    """
    return bool(_EMAIL_REGEX.match(email)) and len(email) <= 254


# =============================================================================
# Passwords
# =============================================================================

def hash_password(password: str) -> str:
    """Generates a bcrypt hash of the password."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a password against its hash."""
    return bcrypt.checkpw(plain_password.encode(), hashed_password.encode())


def validate_password_strength(password: str) -> dict[str, bool]:
    """
    Validates password requirements.
    Returns a dict with each requirement and whether it's met.
    """
    return {
        "min_length": len(password) >= 8,
        "has_uppercase": bool(re.search(r"[A-Z]", password)),
        "has_lowercase": bool(re.search(r"[a-z]", password)),
        "has_number": bool(re.search(r"\d", password)),
    }


def is_password_valid(password: str) -> bool:
    """Returns True if password meets all requirements."""
    checks = validate_password_strength(password)
    return all(checks.values())


# =============================================================================
# Email link tokens (verification and password reset)
# =============================================================================

def hash_token(token: str) -> str:
    """
    Returns the value stored in the DB for an email link token.
    A plain SHA-256 is enough: tokens are 256-bit random values.
    """
    return hashlib.sha256(token.encode()).hexdigest()


# =============================================================================
# JWT Tokens
# =============================================================================

def create_access_token(doctor_id: str, token_version: int) -> str:
    """
    Creates a JWT with the doctor's ID and current token_version.
    Expires according to JWT_EXPIRATION_MINUTES (2 hours by default).
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": doctor_id,
        "ver": token_version,
        # Random id: two logins in the same second must not get the same JWT,
        # or logging out one would close the other. Not checked on validation,
        # so JWTs issued before it was added stay valid.
        "jti": secrets.token_urlsafe(16),
        "iat": now,
        "exp": now + timedelta(minutes=settings.JWT_EXPIRATION_MINUTES),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def get_session_doctor_id(request: Request, db: Session) -> str | None:
    """
    Returns the doctor_id of the session in the request cookie, or None.
    This is the only place where a session is validated: signature, expiry,
    revoked_tokens (logout) and token_version (password change, password reset
    or deleted account), both read from the DB in a single query.
    """
    token = get_token_from_cookie(request)
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except InvalidTokenError:
        return None

    doctor_id = payload.get("sub")
    version = payload.get("ver")
    if not doctor_id or version is None:
        return None

    row = db.query(
        Doctor.token_version,
        exists().where(RevokedToken.token_hash == hash_token(token)),
    ).filter(Doctor.id == doctor_id).first()
    if row is None:
        return None
    current_version, revoked = row
    return doctor_id if version == current_version and not revoked else None


def revoke_all_sessions(doctor: Doctor) -> None:
    """
    Revokes every open session of the doctor. The caller must commit.
    Incremented in SQL so that simultaneous changes are not lost.
    """
    doctor.token_version = Doctor.token_version + 1


def revoke_token(token: str, db: Session) -> None:
    """
    Closes one session (logout) by storing the JWT hash until its expiry.
    Stored in the DB so it survives restarts; expired rows are deleted here.
    """
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except InvalidTokenError:
        return  # Already invalid, nothing to revoke

    expires_at = datetime.fromtimestamp(payload["exp"], timezone.utc)
    db.execute(
        insert(RevokedToken)
        .values(token_hash=hash_token(token), expires_at=expires_at)
        .on_conflict_do_nothing(index_elements=[RevokedToken.token_hash])
    )
    db.execute(delete(RevokedToken).where(RevokedToken.expires_at < func.now()))
    db.commit()


# =============================================================================
# httpOnly Cookies
# =============================================================================

def set_auth_cookie(response: Response, token: str) -> None:
    """Sets authentication cookie (httpOnly, secure, samesite)."""
    response.set_cookie(
        key="privateform_token",
        value=token,
        httponly=True,
        secure=True,                          # HTTPS only
        samesite="strict",
        max_age=settings.JWT_EXPIRATION_MINUTES * 60,  # Same duration as JWT
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    """Removes authentication cookie."""
    response.delete_cookie(
        key="privateform_token",
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )


def get_token_from_cookie(request: Request) -> str | None:
    """Extracts token from request cookie."""
    return request.cookies.get("privateform_token")


# =============================================================================
# Dependency: Get authenticated doctor
# =============================================================================

def get_current_doctor_id(request: Request, db: Annotated[Session, Depends(get_db)]) -> str:
    """
    FastAPI dependency that extracts and validates token from cookie.
    Returns doctor_id if valid.
    Raises HTTP 401 if there's no token or it's invalid/expired/revoked.
    """
    if not get_token_from_cookie(request):
        raise HTTPException(status_code=401, detail="Non authentifié")

    doctor_id = get_session_doctor_id(request, db)
    if not doctor_id:
        raise HTTPException(status_code=401, detail="Session expirée")

    return doctor_id
