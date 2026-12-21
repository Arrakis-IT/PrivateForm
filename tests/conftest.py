# =============================================================================
# PrivateForm - Test configuration
# =============================================================================
# Runs inside docker-compose.test.yml (bash scripts/run-tests.sh).
# - Secrets are generated at random on every run: no real secret is used.
# - Outgoing email is replaced by an in-memory list: nothing leaves the machine.
# - The database is migrated with Alembic once, then emptied before each test.
# =============================================================================

import os
import re
import secrets

from cryptography.fernet import Fernet

# Must be set before any app module is imported (settings are read at import)
os.environ["JWT_SECRET"] = secrets.token_hex(32)
os.environ["APP_SECRET_KEY"] = secrets.token_hex(32)
os.environ["PDF_MASTER_KEY"] = Fernet.generate_key().decode()
os.environ["BREVO_API_KEY"] = ""
os.environ["HCAPTCHA_SITE_KEY"] = ""
os.environ["HCAPTCHA_SECRET_KEY"] = ""
os.environ["APP_DEBUG"] = "false"

# Every test empties the tables: refuse anything but a test database
if not os.environ.get("DB_NAME", "").endswith("_test"):
    raise RuntimeError("Tests only run against a database whose name ends in _test")

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.core.rate_limiter as rate_limiter
import app.email.service as email_service
from app.auth.crypto import encrypt_pdf_password
from app.auth.utils import hash_password
from app.core.database import SessionLocal, engine
from app.core.models import Doctor
from app.main import app

BASE_URL = "https://testserver"
APP_TABLES = "doctors, forms, questions, verification_tokens, password_reset_tokens, revoked_tokens"


def alembic_config() -> Config:
    return Config("alembic.ini")


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    command.upgrade(alembic_config(), "head")


@pytest.fixture(autouse=True)
def clean_state():
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {APP_TABLES} CASCADE"))
    for value in vars(rate_limiter).values():
        if isinstance(value, rate_limiter.RateLimiter):
            value._attempts.clear()
    rate_limiter.brevo_quota.__init__()
    yield


@pytest.fixture(autouse=True)
def sent_emails(monkeypatch):
    """Replaces the Brevo call; each sent email is appended to this list."""
    sent = []

    async def fake_send_email(**kwargs):
        sent.append(kwargs)
        return True

    monkeypatch.setattr(email_service, "_send_email", fake_send_email)
    return sent


def new_client() -> TestClient:
    return TestClient(app, base_url=BASE_URL, follow_redirects=False)


@pytest.fixture
def client() -> TestClient:
    return new_client()


def client_with_jwt(jwt_value: str) -> TestClient:
    """A separate browser holding a copy of the given JWT."""
    c = new_client()
    c.headers["cookie"] = f"privateform_token={jwt_value}"
    return c


def create_doctor(email: str = "doctor@example.com", password: str = "Pass1word",
                  verified: bool = True) -> str:
    with SessionLocal() as db:
        doctor = Doctor(
            email=email, password_hash=hash_password(password),
            pdf_encryption_password=encrypt_pdf_password("Pdfpass123"),
            last_name="Test", first_name="Doctor", is_verified=verified,
        )
        db.add(doctor)
        db.commit()
        return doctor.id


def login(email: str = "doctor@example.com", password: str = "Pass1word") -> TestClient:
    """Logs in from a new browser and returns it."""
    c = new_client()
    r = c.post("/login", data={"email": email, "password": password})
    assert r.status_code == 302, r.text[:300]
    return c


def home_status(c: TestClient) -> int:
    return c.get("/doctor/home").status_code


def link_token(email: dict) -> str:
    """Extracts the token of the link in a sent email."""
    return re.search(r"token=([\w-]+)", email["html_body"]).group(1)


def db_rows(sql: str, **params) -> list:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).fetchall()
