"""Pages and messages around sessions and links."""

import pytest
from sqlalchemy import text

from conftest import create_doctor, engine, link_token, login, new_client

SESSION_CHECK = "/doctor/session-check"


def test_session_check_status():
    create_doctor()
    c = login()
    assert c.get(SESSION_CHECK).status_code == 204
    assert c.get(SESSION_CHECK).headers["cache-control"] == "no-store"
    assert new_client().get(SESSION_CHECK).status_code == 401
    c.get("/logout")
    assert c.get(SESSION_CHECK).status_code == 401


def test_doctor_pages_poll_the_session_and_public_pages_do_not():
    create_doctor()
    c = login()
    form_id = c.post("/doctor/form/new", json={"name": "Formulaire", "questions": [
        {"text": "Question ?", "question_type": "text"}]}).json()["form_id"]
    for url in ("/doctor/home", "/doctor/profile", "/doctor/form/new", f"/doctor/form/{form_id}/edit"):
        assert SESSION_CHECK in c.get(url).text, url
    for url in ("/", "/login", "/register", "/forgot-password"):
        assert SESSION_CHECK not in new_client().get(url).text, url


def test_session_notice_text_is_generic():
    page = new_client().get("/login").text
    assert "Votre session n'est plus active. Veuillez vous reconnecter." in page
    assert "2 heures d'inactivité" not in page
    assert "Se reconnectez" not in page


@pytest.mark.parametrize("token", ["", "unknown-token"])
def test_reset_page_with_invalid_link_shows_a_message(token):
    page = new_client().get("/reset-password", params={"token": token} if token else None).text
    assert "Lien invalide ou expiré" in page
    assert 'href="/forgot-password"' in page
    assert 'id="password-input"' not in page


def test_reset_page_with_used_link_shows_a_message(sent_emails):
    create_doctor()
    new_client().post("/forgot-password", data={"email": "doctor@example.com"})
    token = link_token(sent_emails[-1])
    assert 'id="password-input"' in new_client().get("/reset-password", params={"token": token}).text
    new_client().post("/reset-password", data={"token": token, "password": "Newpass123"})
    page = new_client().get("/reset-password", params={"token": token}).text
    assert "Lien invalide ou expiré" in page
    assert 'id="password-input"' not in page


def test_login_errors_are_shown_and_keep_the_email():
    create_doctor()
    create_doctor("pending@example.com", verified=False)

    wrong = new_client().post("/login", data={"email": "doctor@example.com", "password": "nope"})
    assert wrong.status_code == 401
    assert "Email ou mot de passe incorrect." in wrong.text
    assert 'value="doctor@example.com"' in wrong.text
    assert "/resend-verification" not in wrong.text

    pending = new_client().post("/login", data={"email": "pending@example.com", "password": "Pass1word"})
    assert "Veuillez vérifier votre email" in pending.text
    assert 'href="/resend-verification"' in pending.text

    # Unverified account with a wrong password: no hint that the account exists
    hidden = new_client().post("/login", data={"email": "pending@example.com", "password": "nope"})
    assert "Email ou mot de passe incorrect." in hidden.text
    assert "/resend-verification" not in hidden.text


def test_login_email_is_escaped():
    page = new_client().post("/login", data={"email": '"><b>x@example.com', "password": "nope"}).text
    assert "<b>x@example.com" not in page


def test_invalid_verification_link_offers_a_new_one():
    page = new_client().get("/verify-email", params={"token": "unknown-token"}).text
    assert "Lien invalide" in page
    assert 'href="/resend-verification"' in page


def test_expired_verification_link_offers_a_new_one(client, sent_emails):
    client.post("/register", data={"last_name": "Nouveau", "first_name": "Docteur", "email": "new@example.com",
                                   "password": "Pass1word", "pdf_password": "Pdfpass123", "terms_accepted": "on"})
    with engine.begin() as conn:
        conn.execute(text("UPDATE verification_tokens SET expires_at = now() - interval '1 second'"))
    page = new_client().get("/verify-email", params={"token": link_token(sent_emails[-1])}).text
    assert "Lien expiré" in page
    assert 'href="/resend-verification"' in page


def test_qr_download_route_is_gone():
    create_doctor()
    c = login()
    form = c.post("/doctor/form/new", json={"name": "Bilan cœur", "questions": [
        {"text": "Question ?", "question_type": "text"}]}).json()
    assert c.get(f"/doctor/form/{form['form_id']}/qr-download").status_code == 404
    share = c.get(f"/doctor/form/{form['form_id']}/share").json()
    assert share["slug"] and share["qr_base64"]
