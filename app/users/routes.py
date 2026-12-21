# =============================================================================
# PrivateForm - Users / Profile Routes
# =============================================================================
# Doctor profile routes: view, edit personal data,
# change login password and PDF encryption password.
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

from typing import Annotated
from zoneinfo import ZoneInfo
from datetime import datetime
from fastapi import APIRouter, Request, Depends
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.settings import settings
from app.core.models import Doctor, MEDICAL_SPECIALTIES, AVAILABLE_COUNTRIES
from app.auth.utils import (
    get_current_doctor_id, hash_password, verify_password,
    is_password_valid, validate_password_strength,
    clear_auth_cookie, revoke_all_sessions,
)
from app.auth.crypto import encrypt_pdf_password
from app.email.service import send_password_changed_email
from app.core.logging import get_logger

logger = get_logger("users.routes")

DbSession = Annotated[Session, Depends(get_db)]
CurrentDoctorId = Annotated[str, Depends(get_current_doctor_id)]

ERR_INVALID_DATA = "Données invalides."
ERR_DOCTOR_NOT_FOUND = "Médecin non trouvé."

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

LUX_TZ = ZoneInfo("Europe/Luxembourg")


# =============================================================================
# Helpers
# =============================================================================

def get_doctor(db: Session, doctor_id: str) -> Doctor | None:
    return db.query(Doctor).filter(Doctor.id == doctor_id).first()


def _validate_profile_fields(last_name: str, first_name: str, specialty: str, country: str) -> str | None:
    if not last_name or not first_name:
        return "Nom et prénom sont obligatoires."
    if specialty and specialty not in MEDICAL_SPECIALTIES:
        return "Spécialité invalide."
    if country and country not in [c[0] for c in AVAILABLE_COUNTRIES]:
        return "Pays invalide."
    return None


def doctor_to_dict(doctor: Doctor) -> dict:
    """Serializes doctor data for template (without passwords)."""
    return {
        "id": doctor.id,
        "email": doctor.email,
        "last_name": doctor.last_name,
        "first_name": doctor.first_name,
        "specialty": doctor.specialty,
        "phone": doctor.phone or "",
        "country": doctor.country or "",
        "newsletter": doctor.newsletter,
        "created_at": doctor.created_at,
    }


# =============================================================================
# GET /doctor/profile — Profile page
# =============================================================================

@router.get("/profile", response_class=HTMLResponse)
async def profile_page(
    request: Request,
    doctor_id: CurrentDoctorId,
    db: DbSession,
):
    doctor = get_doctor(db, doctor_id)
    if not doctor:
        return RedirectResponse(url="/login")

    # Format registration date in Luxembourg timezone
    created_str = ""
    if doctor.created_at:
        created_lux = doctor.created_at.astimezone(LUX_TZ)
        created_str = created_lux.strftime("%d/%m/%Y à %H:%M (CET)")

    return templates.TemplateResponse(request, "forms/profile.html", {
        "session_check": True,
        "doctor": doctor_to_dict(doctor),
        "created_at_formatted": created_str,
        "specialties": MEDICAL_SPECIALTIES,
        "countries": AVAILABLE_COUNTRIES,
    })


# =============================================================================
# POST /doctor/profile — Update profile data
# =============================================================================

@router.post("/profile/update", response_class=JSONResponse)
async def profile_update(
    request: Request,
    doctor_id: CurrentDoctorId,
    db: DbSession,
):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": ERR_INVALID_DATA}, status_code=400)

    doctor = get_doctor(db, doctor_id)
    if not doctor:
        return JSONResponse({"success": False, "error": ERR_DOCTOR_NOT_FOUND}, status_code=404)

    # Editable fields
    last_name = (body.get("last_name") or "").strip()
    first_name = (body.get("first_name") or "").strip()
    specialty = (body.get("specialty") or "").strip()
    phone = (body.get("phone") or "").strip()
    country = (body.get("country") or "").strip()
    newsletter = bool(body.get("newsletter", False))

    error = _validate_profile_fields(last_name, first_name, specialty, country)
    if error:
        return JSONResponse({"success": False, "error": error}, status_code=400)

    # Apply changes
    doctor.last_name = last_name
    doctor.first_name = first_name
    doctor.specialty = specialty if specialty else None
    doctor.phone = phone if phone else None
    doctor.country = country if country else None
    doctor.newsletter = newsletter

    db.commit()
    logger.info("Profile updated")

    return JSONResponse({"success": True, "message": "Profil mis à jour avec succès."})


# =============================================================================
# GET /doctor/session-check — Polled by the pages to detect a closed session
# =============================================================================

@router.get("/session-check", status_code=204)
async def session_check(doctor_id: CurrentDoctorId):
    """Returns 204 if the session is valid; the dependency raises 401 otherwise."""
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


# =============================================================================
# POST /doctor/profile/change-password — Change login password
# =============================================================================

@router.post("/profile/change-password", response_class=JSONResponse)
async def change_password(
    request: Request,
    doctor_id: CurrentDoctorId,
    db: DbSession,
):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": ERR_INVALID_DATA}, status_code=400)

    doctor = get_doctor(db, doctor_id)
    if not doctor:
        return JSONResponse({"success": False, "error": ERR_DOCTOR_NOT_FOUND}, status_code=404)

    current_password = body.get("current_password", "")
    new_password = body.get("new_password", "")
    confirm_password = body.get("confirm_password", "")

    # Verify current password
    if not verify_password(current_password, doctor.password_hash):
        return JSONResponse({"success": False, "error": "Mot de passe actuel incorrect."}, status_code=400)

    # Verify match
    if new_password != confirm_password:
        return JSONResponse({"success": False, "error": "Les mots de passe ne correspondent pas."}, status_code=400)

    # Validate new password
    if not is_password_valid(new_password):
        return JSONResponse({"success": False, "error": "Le mot de passe doit contenir au moins 8 caractères, une lettre majuscule, une minuscule et un chiffre."}, status_code=400)

    # Apply
    doctor.password_hash = hash_password(new_password)
    revoke_all_sessions(doctor)
    db.commit()

    # Send confirmation email
    try:
        now_lux = datetime.now(LUX_TZ)
        await send_password_changed_email(doctor.email, f"{doctor.first_name} {doctor.last_name}", now_lux.strftime("%d/%m/%Y à %H:%M (CET)"))
    except Exception as e:
        logger.warning(f"Error sending password change email: {e}")

    logger.info("Login password changed")

    # All sessions are revoked, including this one
    response = JSONResponse({"success": True, "message": "Mot de passe modifié. Vous allez être déconnecté.", "logout": True})
    clear_auth_cookie(response)
    return response


# =============================================================================
# POST /doctor/profile/change-pdf-password — Change PDF password
# =============================================================================

@router.post("/profile/change-pdf-password", response_class=JSONResponse)
async def change_pdf_password(
    request: Request,
    doctor_id: CurrentDoctorId,
    db: DbSession,
):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": ERR_INVALID_DATA}, status_code=400)

    doctor = get_doctor(db, doctor_id)
    if not doctor:
        return JSONResponse({"success": False, "error": ERR_DOCTOR_NOT_FOUND}, status_code=404)

    new_pdf_password = body.get("new_pdf_password", "")
    confirm_pdf_password = body.get("confirm_pdf_password", "")

    if not new_pdf_password:
        return JSONResponse({"success": False, "error": "Le mot de passe PDF est obligatoire."}, status_code=400)

    if new_pdf_password != confirm_pdf_password:
        return JSONResponse({"success": False, "error": "Les mots de passe PDF ne correspondent pas."}, status_code=400)

    # Apply 
    doctor.pdf_encryption_password = encrypt_pdf_password(new_pdf_password)

    db.commit()

    logger.info("PDF password changed")

    return JSONResponse({"success": True, "message": "Mot de passe PDF mis à jour avec succès."})


# =============================================================================
# POST /doctor/profile/delete-account — Permanent account deletion
# =============================================================================

@router.post("/profile/delete-account", response_class=JSONResponse)
async def delete_account(
    request: Request,
    doctor_id: CurrentDoctorId,
    db: DbSession,
):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": ERR_INVALID_DATA}, status_code=400)

    doctor = get_doctor(db, doctor_id)
    if not doctor:
        return JSONResponse({"success": False, "error": ERR_DOCTOR_NOT_FOUND}, status_code=404)

    # Require password confirmation
    password = body.get("password", "")
    if not verify_password(password, doctor.password_hash):
        return JSONResponse({"success": False, "error": "Mot de passe incorrect."}, status_code=400)

    # Delete doctor — cascades to forms, questions, tokens.
    # Every open session stops being valid because the doctor no longer exists.
    db.delete(doctor)
    db.commit()

    logger.info("Account permanently deleted")

    response = JSONResponse({"success": True})
    clear_auth_cookie(response)
    return response
