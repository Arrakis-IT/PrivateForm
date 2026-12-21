"""Verification and password reset links: hashed storage, lifetime, single use."""

from sqlalchemy import text

from app.auth.utils import hash_token
from conftest import create_doctor, db_rows, engine, link_token, login, new_client


def tokens_in_db(table: str, email: str) -> list:
    return [r[0] for r in db_rows(
        f"SELECT t.token FROM {table} t JOIN doctors d ON d.id = t.doctor_id "
        "WHERE d.email = :e ORDER BY t.created_at", e=email)]


def lifetime_seconds(table: str) -> float:
    return float(db_rows(f"SELECT max(extract(epoch FROM expires_at - created_at)) FROM {table}")[0][0])


def is_verified(email: str) -> bool:
    return db_rows("SELECT is_verified FROM doctors WHERE email = :e", e=email)[0][0]


def register(client, email="new@example.com"):
    return client.post("/register", data={
        "last_name": "Nouveau", "first_name": "Docteur", "email": email,
        "password": "Pass1word", "pdf_password": "Pdfpass123", "terms_accepted": "on"})


def test_verification_link_is_hashed_and_lasts_24_hours(client, sent_emails):
    assert register(client).status_code == 302
    token = link_token(sent_emails[-1])
    assert tokens_in_db("verification_tokens", "new@example.com") == [hash_token(token)]
    assert round(lifetime_seconds("verification_tokens") / 3600) == 24

    new_client().get("/verify-email", params={"token": hash_token(token)})  # the stored value is not a link
    assert not is_verified("new@example.com")
    new_client().get("/verify-email", params={"token": token})
    assert is_verified("new@example.com")


def test_verification_link_is_single_use(client, sent_emails):
    register(client)
    token = link_token(sent_emails[-1])
    new_client().get("/verify-email", params={"token": token})
    second = new_client().get("/verify-email", params={"token": token})
    assert "Lien invalide" in second.text


def test_resend_verification_gives_a_working_link(client, sent_emails):
    register(client)
    assert client.post("/resend-verification", data={"email": "new@example.com"}).status_code == 200
    new_client().get("/verify-email", params={"token": link_token(sent_emails[-1])})
    login("new@example.com")


def test_reset_links_are_hashed_and_last_1_hour(sent_emails):
    create_doctor()
    links = []
    for _ in range(3):
        new_client().post("/forgot-password", data={"email": "doctor@example.com"})
        links.append(link_token(sent_emails[-1]))
    assert tokens_in_db("password_reset_tokens", "doctor@example.com") == [hash_token(t) for t in links]
    assert round(lifetime_seconds("password_reset_tokens") / 60) == 60
    assert "1 heure" in sent_emails[-1]["html_body"]
    assert "24 heures" not in sent_emails[-1]["html_body"]


def test_using_one_reset_link_invalidates_the_others(sent_emails):
    create_doctor()
    links = []
    for _ in range(3):
        new_client().post("/forgot-password", data={"email": "doctor@example.com"})
        links.append(link_token(sent_emails[-1]))

    assert new_client().post("/reset-password", data={"token": links[1], "password": "Newpass123"}).status_code == 302
    for token in links:  # 200 = "invalid link" page, the password is not changed
        r = new_client().post("/reset-password", data={"token": token, "password": "Hacked123"})
        assert r.status_code == 200
    login(password="Newpass123")


def test_expired_reset_link_is_refused(sent_emails):
    create_doctor()
    new_client().post("/forgot-password", data={"email": "doctor@example.com"})
    token = link_token(sent_emails[-1])
    with engine.begin() as conn:
        conn.execute(text("UPDATE password_reset_tokens SET expires_at = now() - interval '1 second'"))
    assert new_client().post("/reset-password", data={"token": token, "password": "Newpass123"}).status_code == 200
    login()  # old password still works
