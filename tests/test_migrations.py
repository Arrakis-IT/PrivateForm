"""
Migrations from schema 0002 (the last one before token_version).

Data that the previous app version would have written is created with SQL at
0002, using only the columns that existed then. After upgrading to head:
old JWTs (without "ver") and old clear-text links must stop working, and the
doctor must still be able to log in. Every migration after 0002 must be
additive: the previous app version keeps inserting and reading doctors.
"""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.auth.crypto import encrypt_pdf_password
from app.auth.utils import hash_password
from app.core.database import get_db
from app.core.settings import settings
from app.main import app
from conftest import alembic_config, client_with_jwt, home_status, new_client

MIGRATION_DB = settings.DB_NAME + "_migrations_test"
OLD_TOKEN = "clear-text-token-from-the-old-version"

# The INSERT and SELECT the previous app version runs (columns as of 0002)
OLD_DOCTOR_COLUMNS = ("id, email, password_hash, pdf_encryption_password, last_name, first_name, "
                      "specialty, phone, country, newsletter, is_verified, form_limit, question_limit")


@pytest.fixture
def migration_db(monkeypatch):
    """An empty database for this test; the app and Alembic point at it."""
    admin = create_engine(settings.DATABASE_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{MIGRATION_DB}"'))
        conn.execute(text(f'CREATE DATABASE "{MIGRATION_DB}"'))
    monkeypatch.setattr(settings, "DB_NAME", MIGRATION_DB)
    engine = create_engine(settings.DATABASE_URL)
    sessions = sessionmaker(bind=engine)

    def db_for_test():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = db_for_test
    yield engine
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{MIGRATION_DB}"'))
    admin.dispose()


def insert_old_doctor(conn, email: str) -> str:
    doctor_id = str(uuid.uuid4())
    conn.execute(text(
        f"INSERT INTO doctors ({OLD_DOCTOR_COLUMNS}) VALUES (:id, :email, :pw, :pdf, 'Ancien', 'Docteur', "
        "NULL, NULL, NULL, false, true, 5, 10)"),
        {"id": doctor_id, "email": email, "pw": hash_password("Oldpass123"),
         "pdf": encrypt_pdf_password("Pdfpass123")})
    return doctor_id


def old_jwt(doctor_id: str) -> str:
    """Same claims as the JWTs the previous version issued (no "ver")."""
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": doctor_id, "iat": now, "exp": now + timedelta(hours=2)},
                      settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def assert_old_app_still_works(engine, email: str):
    with engine.begin() as conn:
        doctor_id = insert_old_doctor(conn, email)
        row = conn.execute(text(f"SELECT {OLD_DOCTOR_COLUMNS} FROM doctors WHERE id = :id"), {"id": doctor_id}).one()
        assert row.email == email
        conn.execute(text("INSERT INTO verification_tokens (id, doctor_id, token, is_used, expires_at) "
                          "VALUES (:id, :d, :t, false, now() + interval '1 day')"),
                     {"id": str(uuid.uuid4()), "d": doctor_id, "t": f"token-{email}"})


def test_upgrade_from_0002_with_old_data(migration_db):
    command.upgrade(alembic_config(), "0002")
    with migration_db.begin() as conn:
        doctor_id = insert_old_doctor(conn, "old@example.com")
        for table in ("verification_tokens", "password_reset_tokens"):
            conn.execute(text(f"INSERT INTO {table} (id, doctor_id, token, is_used, expires_at) "
                              "VALUES (:id, :d, :t, false, now() + interval '1 day')"),
                         {"id": str(uuid.uuid4()), "d": doctor_id, "t": f"{OLD_TOKEN}-{table}"})
    old_session = old_jwt(doctor_id)

    # Migrate one step at a time; the previous version must keep working after each
    for revision in ("0003", "0004"):
        command.upgrade(alembic_config(), revision)
        assert_old_app_still_works(migration_db, f"old-app-after-{revision}@example.com")

    with migration_db.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0004"
        assert conn.execute(text("SELECT token_version FROM doctors WHERE id = :id"), {"id": doctor_id}).scalar() == 0
        # Tokens from before 0003 were deleted (tokens added after 0003 are kept, but are clear text and useless)
        assert conn.execute(text("SELECT count(*) FROM password_reset_tokens")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM verification_tokens WHERE token LIKE :t"),
                            {"t": OLD_TOKEN + "%"}).scalar() == 0

    c = client_with_jwt(old_session)
    assert home_status(c) == 401
    assert c.get("/login").status_code == 200
    r = new_client().post("/reset-password", data={"token": f"{OLD_TOKEN}-password_reset_tokens", "password": "Hacked123"})
    assert r.status_code == 200 and "Lien invalide ou expiré" in r.text

    login = new_client()
    assert login.post("/login", data={"email": "old@example.com", "password": "Oldpass123"}).status_code == 302
    assert home_status(login) == 200


def test_downgrade_and_upgrade_again(migration_db):
    cfg = alembic_config()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0002")
    with migration_db.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0002"
        assert conn.execute(text("SELECT to_regclass('revoked_tokens')")).scalar() is None
    command.upgrade(cfg, "head")
    with migration_db.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0004"
