"""Server-side session revocation: token_version, logout and crafted JWTs."""

from datetime import datetime, timedelta, timezone

import jwt
import pytest

import app.auth.utils as auth_utils
from app.core.settings import settings
from conftest import client_with_jwt, create_doctor, db_rows, home_status, link_token, login, new_client

NEW_PASSWORD = "Newpass123"


def request_reset_link(sent_emails, email="doctor@example.com") -> str:
    new_client().post("/forgot-password", data={"email": email})
    return link_token(sent_emails[-1])


def reset(token: str, password: str = NEW_PASSWORD) -> int:
    return new_client().post("/reset-password", data={"token": token, "password": password}).status_code


def test_jwt_carries_token_version():
    doctor_id = create_doctor()
    payload = jwt.decode(login().cookies["privateform_token"], settings.JWT_SECRET,
                         algorithms=[settings.JWT_ALGORITHM])
    assert payload["sub"] == doctor_id
    assert payload["ver"] == 0
    assert len(payload["jti"]) >= 20


def test_reset_closes_every_session(sent_emails):
    create_doctor()
    a, b = login(), login()
    assert (home_status(a), home_status(b)) == (200, 200)

    assert reset(request_reset_link(sent_emails)) == 302

    assert (home_status(a), home_status(b)) == (401, 401)
    # A closed session must not loop between /login and /doctor/home
    assert [a.get(u).status_code for u in ("/", "/login", "/register")] == [200, 200, 200]
    assert new_client().post("/login", data={"email": "doctor@example.com", "password": "Pass1word"}).status_code == 401
    login(password=NEW_PASSWORD)


def test_weak_password_keeps_link_and_sessions(sent_emails):
    create_doctor()
    a = login()
    token = request_reset_link(sent_emails)
    assert reset(token, "weak") == 400
    assert home_status(a) == 200
    assert reset(token) == 302


def test_reset_does_not_touch_other_doctors(sent_emails):
    create_doctor()
    create_doctor("other@example.com")
    other = login("other@example.com")
    other_link = request_reset_link(sent_emails, "other@example.com")
    assert reset(request_reset_link(sent_emails)) == 302
    assert home_status(other) == 200
    assert reset(other_link, "weak") == 400  # 400: link still valid, only the password is refused


def test_password_change_closes_every_session():
    create_doctor()
    a, b = login(), login()
    copied = client_with_jwt(a.cookies["privateform_token"])
    body = {"current_password": "Pass1word", "new_password": NEW_PASSWORD, "confirm_password": NEW_PASSWORD}

    wrong = a.post("/doctor/profile/change-password", json={**body, "current_password": "nope"})
    assert wrong.status_code == 400
    assert home_status(b) == 200

    r = a.post("/doctor/profile/change-password", json=body)
    assert r.status_code == 200
    assert "privateform_token" not in a.cookies  # cookie removed in this browser
    assert (home_status(copied), home_status(b)) == (401, 401)
    assert a.get("/login").status_code == 200
    login(password=NEW_PASSWORD)


def test_pdf_password_change_keeps_session():
    create_doctor()
    a = login()
    r = a.post("/doctor/profile/change-pdf-password",
               json={"new_pdf_password": "Pdfother123", "confirm_pdf_password": "Pdfother123"})
    assert r.status_code == 200
    assert home_status(a) == 200


def test_account_deletion_closes_every_session():
    doctor_id = create_doctor()
    a, b = login(), login()
    copied = client_with_jwt(a.cookies["privateform_token"])
    form = a.post("/doctor/form/new", json={"name": "Formulaire", "questions": [{"text": "Question ?", "question_type": "text"}]})
    assert form.status_code == 200, form.text

    assert a.post("/doctor/profile/delete-account", json={"password": "nope"}).status_code == 400
    assert home_status(b) == 200

    assert a.post("/doctor/profile/delete-account", json={"password": "Pass1word"}).status_code == 200
    assert (home_status(copied), home_status(b)) == (401, 401)
    assert b.get("/login").status_code == 200
    for table in ("forms", "verification_tokens", "password_reset_tokens"):
        assert db_rows(f"SELECT count(*) FROM {table} WHERE doctor_id = :d", d=doctor_id)[0][0] == 0


def test_logout_closes_only_that_session():
    create_doctor()
    a, b = login(), login()
    jwt_a = a.cookies["privateform_token"]
    assert a.get("/logout").status_code == 302
    assert (home_status(client_with_jwt(jwt_a)), home_status(b)) == (401, 200)


def test_sessions_opened_in_the_same_second_are_distinct(monkeypatch):
    frozen = datetime.now(timezone.utc)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(auth_utils, "datetime", FrozenDatetime)  # both logins in the same second
    create_doctor()
    a, b = login(), login()
    assert a.cookies["privateform_token"] != b.cookies["privateform_token"]
    a.get("/logout")
    assert (home_status(a), home_status(b)) == (401, 200)


def test_session_issued_before_jti_stays_valid():
    """JWTs issued before the jti claim existed: valid, and logout closes only that one."""
    doctor_id = create_doctor()
    old = crafted_jwt(doctor_id, ver=0)
    assert "jti" not in jwt.decode(old, options={"verify_signature": False})
    other = login()
    assert home_status(client_with_jwt(old)) == 200
    client_with_jwt(old).get("/logout")
    assert (home_status(client_with_jwt(old)), home_status(other)) == (401, 200)


def crafted_jwt(doctor_id: str, key: str | None = None, **claims) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": doctor_id, "iat": now, "exp": now + timedelta(hours=1), **claims}
    payload = {k: v for k, v in payload.items() if v is not ...}
    return jwt.encode(payload, key or settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


@pytest.mark.parametrize("claims, valid", [
    ({"ver": 0}, True),
    ({}, False),                                     # JWT issued before token_version
    ({"ver": None}, False),
    ({"ver": 1}, False),                             # future version
    ({"ver": 0, "sub": "unknown-doctor"}, False),
    ({"sub": "unknown-doctor"}, False),
    ({"ver": 0, "key": "x" * 64}, False),            # signed with another key
    ({"ver": 0, "exp": datetime.now(timezone.utc) - timedelta(seconds=5)}, False),
])
def test_crafted_jwts(claims, valid):
    doctor_id = create_doctor()
    claims = dict(claims)
    key = claims.pop("key", None)
    sub = claims.pop("sub", doctor_id)
    c = client_with_jwt(crafted_jwt(sub, key, **claims))
    assert home_status(c) == (200 if valid else 401)
    assert c.get("/login").status_code == (307 if valid else 200)


def test_old_version_jwt_refused_after_revocation(sent_emails):
    doctor_id = create_doctor()
    old = crafted_jwt(doctor_id, ver=0)
    assert reset(request_reset_link(sent_emails)) == 302
    assert home_status(client_with_jwt(old)) == 401
    assert home_status(client_with_jwt(crafted_jwt(doctor_id, ver=1))) == 200
