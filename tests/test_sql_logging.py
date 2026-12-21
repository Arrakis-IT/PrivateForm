"""SQL errors must not carry bound parameters (tokens, emails) into the logs."""

import secrets
import traceback

import pytest
from sqlalchemy import text

from app.auth.utils import hash_token
from conftest import engine, new_client


@pytest.fixture
def broken_verification_table():
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE verification_tokens RENAME TO verification_tokens_hidden"))
    yield
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE verification_tokens_hidden RENAME TO verification_tokens"))


def test_sql_error_does_not_contain_the_token(broken_verification_table):
    token = secrets.token_urlsafe(16)  # built at run time, so it is not in this file's source
    with pytest.raises(Exception) as error:
        new_client().get("/verify-email", params={"token": token})
    details = "".join(traceback.format_exception(error.value))
    assert "UndefinedTable" in details
    assert token not in details
    assert hash_token(token) not in details
