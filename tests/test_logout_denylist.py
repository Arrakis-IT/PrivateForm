"""Logout denylist kept in PostgreSQL (revoked_tokens)."""

from datetime import datetime, timezone

import jwt
from sqlalchemy import event, text

from app.auth.utils import hash_token
from conftest import client_with_jwt, create_doctor, db_rows, engine, home_status, login, new_client


def revoked_rows() -> list:
    return [r[0] for r in db_rows("SELECT token_hash FROM revoked_tokens ORDER BY token_hash")]


def test_logout_stores_only_the_hash_until_expiry():
    create_doctor()
    a = login()
    token = a.cookies["privateform_token"]
    a.get("/logout")
    assert revoked_rows() == [hash_token(token)]
    expires_at = db_rows("SELECT expires_at FROM revoked_tokens")[0][0]
    exp = jwt.decode(token, options={"verify_signature": False})["exp"]
    assert expires_at == datetime.fromtimestamp(exp, timezone.utc)


def test_revocation_is_read_from_the_database():
    """Nothing is kept in memory: the row alone decides, so it survives restarts."""
    create_doctor()
    a = login()
    token = a.cookies["privateform_token"]
    a.get("/logout")
    assert home_status(client_with_jwt(token)) == 401

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM revoked_tokens"))
    assert home_status(client_with_jwt(token)) == 200

    with engine.begin() as conn:
        conn.execute(text("INSERT INTO revoked_tokens VALUES (:h, now() + interval '1 hour')"),
                     {"h": hash_token(token)})
    assert home_status(client_with_jwt(token)) == 401


def test_logout_deletes_expired_rows():
    create_doctor()
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO revoked_tokens VALUES ('expired-row', now() - interval '1 minute'), "
                          "('valid-row', now() + interval '1 hour')"))
    login().get("/logout")
    rows = revoked_rows()
    assert "expired-row" not in rows
    assert "valid-row" in rows
    assert len(rows) == 2


def test_repeated_or_invalid_logouts_do_not_fail():
    create_doctor()
    token = login().cookies["privateform_token"]
    assert client_with_jwt(token).get("/logout").status_code == 302
    assert client_with_jwt(token).get("/logout").status_code == 302
    assert client_with_jwt("garbage").get("/logout").status_code == 302
    assert new_client().get("/logout").status_code == 302
    assert len(revoked_rows()) == 1


def test_session_check_uses_a_single_query():
    create_doctor()
    c = login()
    c.get("/doctor/session-check")  # warm up the connection pool
    statements = []

    def count(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        assert c.get("/doctor/session-check").status_code == 204
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(statements) == 1, statements
