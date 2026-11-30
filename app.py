import os
import uuid
import datetime
import base64
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_file, session
from werkzeug.security import generate_password_hash, check_password_hash
import random

from config import (
    SECRET_KEY, PORT, HOST, UPLOAD_DIR, LICENSE_DIR, DB_PATH,
    APP_BASE_URL, DEFAULT_INVIGILATOR_EMAIL, DEFAULT_L3_EMAIL, DEFAULT_L4_EMAIL,
    DEFAULT_PRINTING_L1_EMAIL, DEFAULT_PRINTING_L2_EMAIL, EMAIL_PROVIDER, GMAIL_USER
)
from database import get_db, init_db
from mapping_service import lookup_mapping, get_all_mapped_users
from email_service import (
    send_approval_request_email,
    send_applicant_status_email,
    send_invigilator_new_candidate_email,
    send_lot_assigned_email,
    send_lot_rescheduled_email,
    send_lot_updated_email,
    send_lot_cancelled_email,
    send_license_issued_email,
    send_otp_email
)
from license_generator import generate_license_bundle

app = Flask(__name__)
app.secret_key = SECRET_KEY

# Ensure tables exist
init_db()

def ensure_photo_on_disk(app_dict):
    if not app_dict or not app_dict.get("photo_filename"):
        return
    file_path = UPLOAD_DIR / app_dict["photo_filename"]
    if not file_path.exists() and app_dict.get("photo_base64"):
        try:
            raw_bytes = base64.b64decode(app_dict["photo_base64"])
            with open(file_path, "wb") as f:
                f.write(raw_bytes)
        except Exception as e:
            print("Error restoring photo from DB base64:", e)

def ensure_license_files_on_disk(app_dict):
    """
    Ensures that generated license PNG card and PDF certificate exist on disk.
    If missing (e.g. after cloud host / Render container restart or spin-down),
    they are dynamically regenerated on the fly from database data.
    """
    if not app_dict or not app_dict.get("license_number"):
        return None, None

    ensure_photo_on_disk(app_dict)

    app_number = app_dict.get("app_number", "temp")
    expected_img = LICENSE_DIR / f"license_{app_number}.png"
    expected_pdf = LICENSE_DIR / f"license_{app_number}.pdf"

    if not expected_img.exists() or not expected_pdf.exists():
        try:
            img_path, pdf_path = generate_license_bundle(app_dict)
            return img_path, pdf_path
        except Exception as e:
            print(f"Error auto-regenerating license bundle for {app_number}:", e)
            return str(expected_img), str(expected_pdf)

    return str(expected_img), str(expected_pdf)

# Helper function to get single application dict
def get_application_by_id(app_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM applications WHERE id = ?", (app_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        data = dict(row)
        ensure_photo_on_disk(data)
        return data
    return None

def get_application_by_number(app_number: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM applications WHERE app_number = ?", (app_number,))
    row = cursor.fetchone()
    conn.close()
    if row:
        data = dict(row)
        ensure_photo_on_disk(data)
        return data
    return None

def log_action(application_id: int, stage: str, action: str, actor_email: str = "", remarks: str = ""):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO action_logs (application_id, stage, action, actor_email, remarks)
        VALUES (?, ?, ?, ?, ?)
    """, (application_id, stage, action, actor_email, remarks))
    conn.commit()
    conn.close()

# ----------------- PAGE 1: APPLICANT PORTAL (APPLY & TRACK) -----------------

@app.route("/")
def index():
    return redirect(url_for("apply"))

@app.route("/apply", methods=["GET", "POST"])
def apply():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        rn_number = request.form.get("rn_number", "").strip().upper()
        blood_group = request.form.get("blood_group", "").strip().upper()
        contact_number = request.form.get("contact_number", "").strip()
        state_dl_number = request.form.get("state_dl_number", "").strip().upper()
        
        photo = request.files.get("photo")
        if not photo or photo.filename == "":
            flash("Please upload a passport-size photograph.", "danger")
            return redirect(url_for("apply"))

        # Save photo & encode base64 for lifetime cloud persistence
        photo_ext = Path(photo.filename).suffix.lower()
        if photo_ext not in [".jpg", ".jpeg", ".png"]:
            photo_ext = ".jpg"
        photo_bytes = photo.read()
        photo_base64 = base64.b64encode(photo_bytes).decode("utf-8")
        photo_filename = f"photo_{int(datetime.datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}{photo_ext}"
        with open(UPLOAD_DIR / photo_filename, "wb") as f:
            f.write(photo_bytes)

        # Lookup GM & VP from Excel Mapping File
        mapped = lookup_mapping(email)
        gm_email = mapped.get("gm_email")
        vp_email = mapped.get("vp_email")

        # Fallback if mapping has no GM email
        if not gm_email:
            gm_email = request.form.get("manual_gm_email", "vishwamurugan24@gmail.com").strip()
        if not vp_email:
            vp_email = request.form.get("manual_vp_email", "vijaykrish0071@gmail.com").strip()

        l3_email = mapped.get("l3_email", DEFAULT_L3_EMAIL)
        l4_email = mapped.get("l4_email", DEFAULT_L4_EMAIL)
        printing_l1_email = mapped.get("printing_l1_email", DEFAULT_PRINTING_L1_EMAIL)
        printing_l2_email = mapped.get("printing_l2_email", DEFAULT_PRINTING_L2_EMAIL)

        # Generate unique App Number
        timestamp_str = datetime.datetime.now().strftime("%y%m")
        unique_suffix = uuid.uuid4().hex[:4].upper()
        app_number = f"RN-DL-{timestamp_str}-{unique_suffix}"

        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO applications (
                app_number, full_name, email, rn_number, blood_group, contact_number,
                state_dl_number, photo_filename, photo_base64, gm_email, vp_email, l3_email, l4_email,
                printing_l1_email, printing_l2_email, status, current_stage
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_GM', 'GM')
        """, (
            app_number, full_name, email, rn_number, blood_group, contact_number,
            state_dl_number, photo_filename, photo_base64, gm_email, vp_email, l3_email, l4_email,
            printing_l1_email, printing_l2_email
        ))
        app_id = cursor.lastrowid
        conn.commit()
        conn.close()

        log_action(app_id, "SUBMISSION", "APPLIED", email, "Application submitted with auto-mapped GM & VP")

        # Load fresh record
        app_data = get_application_by_id(app_id)

        # 1. Trigger email to GM for Approval
        send_approval_request_email(gm_email, "General Manager (GM)", "GM", app_data)

        # 2. Trigger confirmation email to Applicant with Approver details
        send_applicant_status_email(
            email, full_name, app_number,
            "Application Submitted",
            f"Your application has been received and routed to your General Manager ({gm_email}) for Level 1 approval.",
            pending_with=f"General Manager (GM) — ({gm_email})"
        )

        flash(f"Application {app_number} submitted successfully! Your GM ({gm_email}) has been notified for approval.", "success")
        return redirect(url_for("apply", tab="track", app_number=app_number))

    # GET Request: Unified Applicant Portal (Apply Form + Live Tracking & History on 1 page)
    tab = request.args.get("tab", "apply")
    query_str = request.args.get("app_number", "").strip() or request.args.get("query", "").strip()
    
    app_data = None
    lot_data = None
    logs = []
    user_history = []
    
    if query_str:
        tab = "track"
        conn = get_db()
        cursor = conn.cursor()
        
        # Check by exact application number first
        cursor.execute("SELECT * FROM applications WHERE UPPER(app_number) = UPPER(?)", (query_str,))
        app_row = cursor.fetchone()
        
        if app_row:
            app_data = dict(app_row)
            cursor.execute("SELECT * FROM action_logs WHERE application_id = ? ORDER BY timestamp DESC", (app_data["id"],))
            logs = [dict(row) for row in cursor.fetchall()]
            
            if app_data.get("lot_id"):
                cursor.execute("SELECT * FROM lots WHERE id = ?", (app_data["lot_id"],))
                lot_row = cursor.fetchone()
                if lot_row:
                    lot_data = dict(lot_row)

            # When user enters a specific application number, display ONLY that application
            user_history = []
        else:
            # Check by email or RN number
            cursor.execute("""
                SELECT * FROM applications 
                WHERE LOWER(email) = LOWER(?) OR UPPER(rn_number) = UPPER(?)
                ORDER BY created_at DESC
            """, (query_str, query_str))
            matches = [dict(row) for row in cursor.fetchall()]
            if matches:
                user_history = matches
                app_data = matches[0]
                cursor.execute("SELECT * FROM action_logs WHERE application_id = ? ORDER BY timestamp DESC", (app_data["id"],))
                logs = [dict(row) for row in cursor.fetchall()]
                if app_data.get("lot_id"):
                    cursor.execute("SELECT * FROM lots WHERE id = ?", (app_data["lot_id"],))
                    lot_row = cursor.fetchone()
                    if lot_row:
                        lot_data = dict(lot_row)
            else:
                flash(f"No records found for '{query_str}'.", "warning")

        conn.close()

    mapped_users = get_all_mapped_users()
    return render_template(
        "apply.html",
        mapped_users=mapped_users,
        tab=tab,
        app_data=app_data,
        lot_data=lot_data,
        logs=logs,
        app_number=query_str,
        user_history=user_history
    )

@app.route("/api/lookup-user")
def api_lookup_user():
    email = request.args.get("email", "").strip()
    result = lookup_mapping(email)
    return jsonify(result)

@app.route("/track")
def track():
    query_str = request.args.get("app_number", "").strip() or request.args.get("query", "").strip()
    return redirect(url_for("apply", tab="track", app_number=query_str))

# ----------------- 1-CLICK ACTION ENDPOINT -----------------

@app.route("/action/decision")
def action_decision():
    token_str = request.args.get("token", "").strip()
    if not token_str:
        return render_template("action_result.html", success=False, message="Invalid or missing action token.")

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM approval_tokens WHERE token = ?", (token_str,))
    token_row = cursor.fetchone()

    if not token_row:
        conn.close()
        return render_template("action_result.html", success=False, message="Action link not recognized or expired.")

    token_data = dict(token_row)
    if token_data["used"] == 1:
        conn.close()
        return render_template("action_result.html", success=False, message="This approval decision has already been processed.")

    # Mark token used
    cursor.execute("UPDATE approval_tokens SET used = 1 WHERE token = ?", (token_str,))
    conn.commit()
    conn.close()

    app_id = token_data["application_id"]
    stage = token_data["stage"]
    action = token_data["action"] # APPROVE or REJECT

    result_msg = process_stage_transition(app_id, stage, action, actor_email="Email Link Sign-Off", remarks="Action via 1-click email token")
    return render_template("action_result.html", success=True, stage=stage, action=action, message=result_msg)

# ----------------- CENTRAL STATE TRANSITION MACHINE -----------------

def process_stage_transition(app_id: int, stage: str, action: str, actor_email: str = "", remarks: str = ""):
    app_data = get_application_by_id(app_id)
    if not app_data:
        return "Application not found"

    app_number = app_data["app_number"]
    applicant_name = app_data["full_name"]
    applicant_email = app_data["email"]

    conn = get_db()
    cursor = conn.cursor()

    if stage == "GM":
        if action == "APPROVE":
            cursor.execute("UPDATE applications SET status = 'PENDING_VP', current_stage = 'VP', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (app_id,))
            conn.commit()
            log_action(app_id, "GM_REVIEW", "APPROVED", actor_email, remarks)
            app_data = get_application_by_id(app_id)

            send_approval_request_email(app_data["vp_email"], "Vice President (VP)", "VP", app_data)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "GM Approved",
                f"Your General Manager ({actor_email}) has approved your request. Your application is now forwarded to your Vice President ({app_data['vp_email']}) for Level 2 review.",
                pending_with=f"Vice President (VP) — ({app_data['vp_email']})"
            )
            conn.close()
            return f"GM Approval recorded for {applicant_name}. Notification dispatched to VP ({app_data['vp_email']})."
        else:
            cursor.execute("UPDATE applications SET status = 'GM_REJECTED', current_stage = 'TERMINATED', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (remarks or "Rejected by GM", app_id))
            conn.commit()
            log_action(app_id, "GM_REVIEW", "REJECTED", actor_email, remarks)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "GM Rejected",
                f"Your driving license application has been rejected by your General Manager ({actor_email}). Reason: {remarks or 'Application declined.'}",
                is_rejection=True,
                pending_with=f"Rejected by General Manager ({actor_email})"
            )
            conn.close()
            return f"GM Rejection recorded for {applicant_name}. Applicant has been notified."

    elif stage == "VP":
        if action == "APPROVE":
            cursor.execute("UPDATE applications SET status = 'PENDING_L3', current_stage = 'L3', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (app_id,))
            conn.commit()
            log_action(app_id, "VP_REVIEW", "APPROVED", actor_email, remarks)
            app_data = get_application_by_id(app_id)

            send_approval_request_email(app_data["l3_email"], "Level 3 Approver (L3)", "L3", app_data)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "VP Approved",
                f"Your Vice President ({actor_email}) has approved your request. Your application is now forwarded to the Level 3 Safety Authority ({app_data['l3_email']}) for review.",
                pending_with=f"Level 3 Safety Authority (L3) — ({app_data['l3_email']})"
            )
            conn.close()
            return f"VP Approval recorded for {applicant_name}. Notification dispatched to L3 Approver ({app_data['l3_email']})."
        else:
            cursor.execute("UPDATE applications SET status = 'VP_REJECTED', current_stage = 'TERMINATED', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (remarks or "Rejected by VP", app_id))
            conn.commit()
            log_action(app_id, "VP_REVIEW", "REJECTED", actor_email, remarks)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "VP Rejected",
                f"Your driving license application has been rejected by your Vice President ({actor_email}). Reason: {remarks or 'Application declined.'}",
                is_rejection=True,
                pending_with=f"Rejected by Vice President ({actor_email})"
            )
            conn.close()
            return f"VP Rejection recorded for {applicant_name}. Applicant has been notified."

    elif stage == "L3":
        if action == "APPROVE":
            cursor.execute("UPDATE applications SET status = 'PENDING_L4', current_stage = 'L4', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (app_id,))
            conn.commit()
            log_action(app_id, "L3_REVIEW", "APPROVED", actor_email, remarks)
            app_data = get_application_by_id(app_id)

            send_approval_request_email(app_data["l4_email"], "Level 4 Approver (L4)", "L4", app_data)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "L3 Approved",
                f"Level 3 Safety Authority ({actor_email}) has approved your request. Your application is now forwarded to the Level 4 Plant Operations Authority ({app_data['l4_email']}) for sign-off.",
                pending_with=f"Level 4 Operations Authority (L4) — ({app_data['l4_email']})"
            )
            conn.close()
            return f"L3 Approval recorded for {applicant_name}. Notification dispatched to L4 Approver ({app_data['l4_email']})."
        else:
            cursor.execute("UPDATE applications SET status = 'L3_REJECTED', current_stage = 'TERMINATED', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (remarks or "Rejected by L3", app_id))
            conn.commit()
            log_action(app_id, "L3_REVIEW", "REJECTED", actor_email, remarks)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "L3 Rejected",
                f"Your driving license application has been rejected by Level 3 Safety Authority ({actor_email}). Reason: {remarks or 'Application declined.'}",
                is_rejection=True,
                pending_with=f"Rejected by Level 3 Authority ({actor_email})"
            )
            conn.close()
            return f"L3 Rejection recorded for {applicant_name}. Applicant has been notified."

    elif stage == "L4":
        if action == "APPROVE":
            cursor.execute("UPDATE applications SET status = 'ALL_APPROVED_AWAITING_LOT', current_stage = 'INVIGILATOR', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (app_id,))
            conn.commit()
            log_action(app_id, "L4_REVIEW", "APPROVED", actor_email, remarks)
            app_data = get_application_by_id(app_id)

            send_invigilator_new_candidate_email(DEFAULT_INVIGILATOR_EMAIL, app_data)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "All 4 Pre-Test Approvals Cleared!",
                f"Congratulations! Level 4 Plant Operations Authority ({actor_email}) has approved your request. All 4 department approvals (GM, VP, L3, L4) are complete. Your application has been routed to the Test Track Invigilator ({DEFAULT_INVIGILATOR_EMAIL}) for LOT scheduling.",
                pending_with=f"Test Track Invigilator — ({DEFAULT_INVIGILATOR_EMAIL})"
            )
            conn.close()
            return f"L4 Approval recorded for {applicant_name}. All 4 approvals complete! Candidate forwarded to Test Track Invigilator ({DEFAULT_INVIGILATOR_EMAIL})."
        else:
            cursor.execute("UPDATE applications SET status = 'L4_REJECTED', current_stage = 'TERMINATED', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (remarks or "Rejected by L4", app_id))
            conn.commit()
            log_action(app_id, "L4_REVIEW", "REJECTED", actor_email, remarks)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "L4 Rejected",
                f"Your driving license application has been rejected by Level 4 Plant Operations Authority ({actor_email}). Reason: {remarks or 'Application declined.'}",
                is_rejection=True,
                pending_with=f"Rejected by Level 4 Authority ({actor_email})"
            )
            conn.close()
            return f"L4 Rejection recorded for {applicant_name}. Applicant has been notified."

    elif stage == "PRINTING_L1":
        if action == "APPROVE":
            cursor.execute("UPDATE applications SET status = 'PENDING_PRINTING_L2', current_stage = 'PRINTING_L2', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (app_id,))
            conn.commit()
            log_action(app_id, "PRINTING_L1_REVIEW", "APPROVED", actor_email, remarks)
            app_data = get_application_by_id(app_id)

            send_approval_request_email(app_data["printing_l2_email"], "Printing Approval Authority (L2)", "PRINTING_L2", app_data)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "Printing L1 Approved! Waiting for L2 Sign-Off",
                f"Your driving license printing request has been approved by Printing Authority Level 1 ({actor_email}) and is now awaiting final authorization from Printing Authority Level 2 ({app_data['printing_l2_email']}).",
                pending_with=f"Printing Authority Level 2 (Print L2) — ({app_data['printing_l2_email']})"
            )
            conn.close()
            return f"Printing L1 Approval recorded for {applicant_name}. Request forwarded to Printing L2 Authority ({app_data['printing_l2_email']})."
        else:
            cursor.execute("UPDATE applications SET status = 'PRINTING_L1_REJECTED', current_stage = 'TERMINATED', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (remarks or "License printing rejected by L1", app_id))
            conn.commit()
            log_action(app_id, "PRINTING_L1_REVIEW", "REJECTED", actor_email, remarks)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "License Printing Rejected by L1",
                f"Your driving license printing authorization was rejected by Printing Authority Level 1 ({actor_email}). Reason: {remarks or 'Printing authorization declined.'}",
                is_rejection=True,
                pending_with=f"Rejected by Printing Authority L1 ({actor_email})"
            )
            conn.close()
            return f"Printing L1 Rejection recorded for {applicant_name}. Applicant notified."

    elif stage == "PRINTING_L2":
        if action == "APPROVE":
            license_num = f"RN-TRK-{datetime.datetime.now().strftime('%Y')}-{app_id:04d}"
            app_data["license_number"] = license_num
            
            img_path, pdf_path = generate_license_bundle(app_data)

            cursor.execute("""
                UPDATE applications SET 
                    status = 'LICENSE_GENERATED',
                    current_stage = 'COMPLETED',
                    license_number = ?,
                    license_img_path = ?,
                    license_pdf_path = ?,
                    updated_at = CURRENT_TIMESTAMP 
                WHERE id = ?
            """, (license_num, img_path, pdf_path, app_id))
            conn.commit()
            log_action(app_id, "PRINTING_L2_REVIEW", "APPROVED", actor_email, remarks)
            log_action(app_id, "LICENSE_GENERATION", "ISSUED", "System", f"Generated License {license_num}")

            send_license_issued_email(
                applicant_email, applicant_name, app_number, license_num, pdf_path,
                approvers_info={
                    "printing_l1": f"Printing Authority L1 ({app_data.get('printing_l1_email', 'Verified')})",
                    "printing_l2": f"Printing Authority L2 ({actor_email})"
                }
            )
            conn.close()
            return f"Printing L2 Approved! Renault Plant Driving License {license_num} has been generated and dispatched to {applicant_email}."
        else:
            cursor.execute("UPDATE applications SET status = 'PRINTING_L2_REJECTED', current_stage = 'TERMINATED', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (remarks or "License printing rejected by L2", app_id))
            conn.commit()
            log_action(app_id, "PRINTING_L2_REVIEW", "REJECTED", actor_email, remarks)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "License Printing Rejected by L2",
                f"Your driving license printing authorization was rejected by Printing Authority Level 2 ({actor_email}). Reason: {remarks or 'Printing authorization declined.'}",
                is_rejection=True,
                pending_with=f"Rejected by Printing Authority L2 ({actor_email})"
            )
            conn.close()
            return f"Printing L2 Rejection recorded for {applicant_name}. Applicant notified."

    conn.close()
    return "Unknown stage or action"

# ----------------- AUTHENTICATION & OTP SERVICES -----------------

@app.route("/api/auth/send-otp", methods=["POST"])
def api_auth_send_otp():
    data = request.get_json(silent=True) or request.form
    email = data.get("email", "").strip().lower()
    purpose = data.get("purpose", "Password Setup").strip()

    if not email or "@" not in email:
        return jsonify({"success": False, "message": "Please enter a valid official email address."}), 400

    code = f"{random.randint(100000, 999999)}"
    expires_at = datetime.datetime.now() + datetime.timedelta(minutes=10)

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE otp_codes SET used = 1 WHERE LOWER(email) = LOWER(?)", (email,))
    cursor.execute("""
        INSERT INTO otp_codes (email, code, purpose, used, expires_at)
        VALUES (?, ?, ?, 0, ?)
    """, (email, code, purpose, expires_at))
    conn.commit()
    conn.close()

    try:
        send_otp_email(email, code, purpose)
        return jsonify({"success": True, "message": f"6-digit security verification code sent to {email}. Valid for 10 minutes."})
    except Exception as e:
        return jsonify({"success": False, "message": f"Unable to dispatch email: {str(e)}"}), 500

@app.route("/api/auth/verify-otp-set-password", methods=["POST"])
def api_auth_verify_otp_set_password():
    data = request.get_json(silent=True) or request.form
    email = data.get("email", "").strip().lower()
    code = data.get("code", "").strip()
    password = data.get("password", "").strip()
    portal_type = data.get("portal_type", "approvals")

    if not email or not code or not password:
        return jsonify({"success": False, "message": "Email, verification code, and new password are required."}), 400

    if len(password) < 6:
        return jsonify({"success": False, "message": "Password must be at least 6 characters long."}), 400

    conn = get_db()
    cursor = conn.cursor()
    now_dt = datetime.datetime.now()
    cursor.execute("""
        SELECT * FROM otp_codes 
        WHERE LOWER(email) = LOWER(?) AND code = ? AND used = 0 AND expires_at > ?
        ORDER BY created_at DESC LIMIT 1
    """, (email, code, now_dt))
    otp_row = cursor.fetchone()

    if not otp_row:
        conn.close()
        return jsonify({"success": False, "message": "Invalid or expired verification code. Please request a new code."}), 400

    # Mark OTP used
    cursor.execute("UPDATE otp_codes SET used = 1 WHERE id = ?", (otp_row["id"],))

    pw_hash = generate_password_hash(password)
    cursor.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(?)", (email,))
    user_row = cursor.fetchone()

    if user_row:
        cursor.execute("UPDATE users SET password_hash = ? WHERE LOWER(email) = LOWER(?)", (pw_hash, email))
    else:
        role = "INVIGILATOR" if portal_type == "invigilator" else "APPROVER"
        cursor.execute("INSERT INTO users (email, password_hash, role, full_name) VALUES (?, ?, ?, ?)",
                       (email, pw_hash, role, email.split("@")[0].title()))
    conn.commit()
    conn.close()

    session["user_email"] = email
    role = data.get("role", "").strip().upper()
    if role and role in ["GM", "VP", "L3", "L4", "PRINTING_L1", "PRINTING_L2"]:
        session[f"approver_{role}_email"] = email
        redirect_target = url_for("approvals_portal", role=role)
    else:
        redirect_target = url_for("invigilator_dashboard") if portal_type == "invigilator" else url_for("approvals_portal")
    return jsonify({"success": True, "message": "Password saved and verified successfully!", "redirect_url": redirect_target})

@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    data = request.get_json(silent=True) or request.form
    email = data.get("email", "").strip().lower()
    password = data.get("password", "").strip()
    portal_type = data.get("portal_type", "approvals")

    if not email or not password:
        return jsonify({"success": False, "message": "Please enter both email and password."}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(?)", (email,))
    user_row = cursor.fetchone()
    conn.close()

    if not user_row:
        return jsonify({
            "success": False,
            "message": "User account not set up yet. Please click 'Setup / Reset Password with OTP' to create your password."
        }), 404

    if not check_password_hash(user_row["password_hash"], password):
        return jsonify({"success": False, "message": "Incorrect password. Please try again or reset password with OTP."}), 401

    session["user_email"] = email
    role = data.get("role", "").strip().upper()
    if role and role in ["GM", "VP", "L3", "L4", "PRINTING_L1", "PRINTING_L2"]:
        session[f"approver_{role}_email"] = email
        redirect_target = url_for("approvals_portal", role=role)
    else:
        redirect_target = url_for("invigilator_dashboard") if portal_type == "invigilator" else url_for("approvals_portal")
    return jsonify({"success": True, "message": "Signed in successfully!", "redirect_url": redirect_target})

@app.route("/auth/logout")
def auth_logout():
    session.pop("user_email", None)
    for r in ["GM", "VP", "L3", "L4", "PRINTING_L1", "PRINTING_L2"]:
        session.pop(f"approver_{r}_email", None)
    session.pop("is_invigilator", None)
    session.pop("is_admin", None)
    session.pop("admin_user", None)
    flash("You have successfully logged out.", "info")
    return redirect(url_for("approvals_portal"))

# ----------------- PAGE 2: DEPARTMENT APPROVALS (6 ROLE HUBS) -----------------

ROLE_CONFIG = {
    "GM": {
        "title": "General Manager (GM)",
        "badge": "1. GM Authority",
        "icon": "fa-user-tie",
        "desc": "Review and grant Level 1 authorization for applicants mapped under your division.",
        "field": "gm_email",
        "default_email": ""
    },
    "VP": {
        "title": "Vice President (VP)",
        "badge": "2. VP Authority",
        "icon": "fa-briefcase",
        "desc": "Review GM-cleared requests and grant Level 2 departmental escalation.",
        "field": "vp_email",
        "default_email": ""
    },
    "L3": {
        "title": "Level 3 Safety Authority",
        "badge": "3. L3 Safety Authority",
        "icon": "fa-shield-halved",
        "desc": "Plant safety certification & validation of candidate eligibility for testing track vehicles.",
        "field": "l3_email",
        "default_email": DEFAULT_L3_EMAIL
    },
    "L4": {
        "title": "Level 4 Operations Authority",
        "badge": "4. L4 Operations Authority",
        "icon": "fa-gears",
        "desc": "Plant operations authorization forwarding candidates to Test Track LOT scheduling.",
        "field": "l4_email",
        "default_email": DEFAULT_L4_EMAIL
    },
    "PRINTING_L1": {
        "title": "Printing Approval (Level 1)",
        "badge": "5. Printing L1 Authority",
        "icon": "fa-stamp",
        "desc": "Initial license card printing authorization for candidates who passed the track test.",
        "field": "printing_l1_email",
        "default_email": DEFAULT_PRINTING_L1_EMAIL
    },
    "PRINTING_L2": {
        "title": "Final Printing Sign-Off & Generation (Level 2)",
        "badge": "6. Printing L2 Authority",
        "icon": "fa-id-card",
        "desc": "Final executive printing sign-off generating the digital badge card and PDF certificate.",
        "field": "printing_l2_email",
        "default_email": DEFAULT_PRINTING_L2_EMAIL
    }
}

@app.route("/approvals")
def approvals_portal():
    role = request.args.get("role", "").strip().upper()

    # If no specific role requested, show the 6 Role Cards Hub!
    if not role or role not in ROLE_CONFIG:
        return render_template("approvals_landing.html")

    cfg = ROLE_CONFIG[role]
    role_session_email = session.get(f"approver_{role}_email") or session.get("user_email")

    if not role_session_email:
        return render_template(
            "approver_role_login.html",
            role=role,
            role_title=cfg["title"],
            role_badge=cfg["badge"],
            role_icon=cfg["icon"],
            role_desc=cfg["desc"],
            default_email=cfg["default_email"]
        )

    # Approver is authenticated for this role! Fetch records for this role & user
    conn = get_db()
    cursor = conn.cursor()
    field_name = cfg["field"]
    cursor.execute(f"SELECT * FROM applications WHERE LOWER({field_name}) = LOWER(?) ORDER BY updated_at DESC", (role_session_email,))
    applications = [dict(row) for row in cursor.fetchall()]
    conn.close()

    pending = [a for a in applications if a["current_stage"] == role]
    history = [a for a in applications if a["current_stage"] != role]

    return render_template(
        "approver_role_dashboard.html",
        role=role,
        role_title=cfg["title"],
        role_badge=cfg["badge"],
        role_icon=cfg["icon"],
        user_email=role_session_email,
        pending=pending,
        history=history
    )

@app.route("/approvals/logout/<role>")
def approver_role_logout(role):
    role = role.upper()
    session.pop(f"approver_{role}_email", None)
    flash(f"Signed out of {role} authority portal.", "info")
    return redirect(url_for("approvals_portal", role=role))

@app.route("/approver")
def approver_dashboard():
    role = request.args.get("role", "GM").upper()
    return redirect(url_for("approvals_portal", role=role))

@app.route("/approver/action", methods=["POST"])
def approver_action():
    app_id = int(request.form.get("application_id"))
    stage = request.form.get("stage")
    action = request.form.get("action")
    remarks = request.form.get("remarks", "")
    actor_email = session.get(f"approver_{stage}_email") or session.get("user_email") or request.form.get("actor_email", f"{stage} Approver")

    msg = process_stage_transition(app_id, stage, action, actor_email, remarks)
    flash(msg, "success" if action == "APPROVE" else "warning")
    return redirect(request.referrer or url_for("approvals_portal", role=stage))

# Shortcuts for direct legacy access
@app.route("/portal/gm")
def portal_gm():
    return redirect(url_for("approvals_portal", role="GM"))

@app.route("/portal/vp")
def portal_vp():
    return redirect(url_for("approvals_portal", role="VP"))

@app.route("/portal/l3")
def portal_l3():
    return redirect(url_for("approvals_portal", role="L3"))

@app.route("/portal/l4")
def portal_l4():
    return redirect(url_for("approvals_portal", role="L4"))

@app.route("/portal/printing/l1")
def portal_printing_l1():
    return redirect(url_for("approvals_portal", role="PRINTING_L1"))

@app.route("/portal/printing/l2")
def portal_printing_l2():
    return redirect(url_for("approvals_portal", role="PRINTING_L2"))

# ----------------- PAGE 3: INVIGILATOR PORTAL -----------------

@app.route("/invigilator/login", methods=["POST"])
def invigilator_login_post():
    username = request.form.get("username", "").strip().lower()
    password = request.form.get("password", "").strip()

    # Exact required credentials: invigilator@renault.com / invigilator
    if username == "invigilator@renault.com" and password == "invigilator":
        session["is_invigilator"] = True
        session["user_email"] = "invigilator@renault.com"
        flash("Welcome to Test Track Invigilator Control Center!", "success")
        return redirect(url_for("invigilator_dashboard"))
    else:
        flash("Invalid invigilator credentials. Use invigilator@renault.com / invigilator", "danger")
        return render_template("invigilator_login.html")

@app.route("/invigilator/logout")
def invigilator_logout():
    session.pop("is_invigilator", None)
    if session.get("user_email") == "invigilator@renault.com":
        session.pop("user_email", None)
    flash("Invigilator signed out successfully.", "info")
    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator")
def invigilator_dashboard():
    if not session.get("is_invigilator"):
        return render_template("invigilator_login.html")

    conn = get_db()
    cursor = conn.cursor()

    # 1. Candidates awaiting LOT assignment
    cursor.execute("""
        SELECT * FROM applications 
        WHERE current_stage IN ('INVIGILATOR', 'REASSIGNED_NEXT_LOT') 
           OR status IN ('ALL_APPROVED_AWAITING_LOT', 'TEST_ABSENT')
        ORDER BY created_at ASC
    """)
    unassigned_candidates = [dict(row) for row in cursor.fetchall()]

    # 2. All LOTs
    cursor.execute("SELECT * FROM lots ORDER BY created_at DESC")
    lots = [dict(row) for row in cursor.fetchall()]

    # 3. Candidates assigned to lots
    cursor.execute("""
        SELECT a.*, l.lot_code, l.test_date, l.test_time, l.venue 
        FROM applications a 
        JOIN lots l ON a.lot_id = l.id 
        WHERE a.current_stage = 'TEST_TRACK'
        ORDER BY l.test_date ASC, a.full_name ASC
    """)
    scheduled_candidates = [dict(row) for row in cursor.fetchall()]

    # 4. Completed Track Evaluations
    cursor.execute("""
        SELECT a.*, l.lot_code 
        FROM applications a 
        LEFT JOIN lots l ON a.lot_id = l.id 
        WHERE a.test_result IS NOT NULL 
        ORDER BY a.updated_at DESC
    """)
    evaluated_candidates = [dict(row) for row in cursor.fetchall()]

    conn.close()
    return render_template(
        "invigilator_dashboard.html",
        unassigned=unassigned_candidates,
        lots=lots,
        scheduled=scheduled_candidates,
        evaluated=evaluated_candidates
    )

@app.route("/invigilator/create-lot", methods=["POST"])
def create_lot():
    lot_code = request.form.get("lot_code", "").strip().upper()
    title = request.form.get("title", "").strip()
    test_date = request.form.get("test_date", "").strip()
    test_time = request.form.get("test_time", "").strip()
    venue = request.form.get("venue", "").strip()
    notes = request.form.get("notes", "").strip()
    invigilator_email = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL).strip()

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO lots (lot_code, title, test_date, test_time, venue, invigilator_email, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (lot_code, title, test_date, test_time, venue, invigilator_email, notes))
        conn.commit()
        flash(f"Track LOT '{lot_code}' created successfully!", "success")
    except Exception as e:
        flash(f"Error creating LOT: {e}", "danger")
    finally:
        conn.close()

    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator/assign-lot", methods=["POST"])
def assign_candidate_lot():
    app_id = int(request.form.get("application_id"))
    lot_id = int(request.form.get("lot_id"))

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM lots WHERE id = ?", (lot_id,))
    lot = dict(cursor.fetchone())

    cursor.execute("""
        UPDATE applications 
        SET lot_id = ?, status = 'LOT_ASSIGNED', current_stage = 'TEST_TRACK', updated_at = CURRENT_TIMESTAMP 
        WHERE id = ?
    """, (lot_id, app_id))
    conn.commit()
    conn.close()

    app_data = get_application_by_id(app_id)
    examiner = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL)
    log_action(app_id, "INVIGILATOR", "ASSIGNED_LOT", examiner, f"Assigned to {lot['lot_code']} ({lot['test_date']} at {lot['venue']})")

    send_lot_assigned_email(
        app_data["email"], app_data["full_name"], app_data["app_number"],
        lot["lot_code"], lot["test_date"], lot["test_time"], lot["venue"]
    )

    flash(f"{app_data['full_name']} successfully scheduled for {lot['lot_code']}! Email dispatched.", "success")
    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator/evaluate", methods=["POST"])
def evaluate_test():
    app_id = int(request.form.get("application_id"))
    result = request.form.get("result") # PASS, FAIL, ABSENT
    remarks = request.form.get("remarks", "").strip()

    app_data = get_application_by_id(app_id)
    if not app_data:
        flash("Application not found", "danger")
        return redirect(url_for("invigilator_dashboard"))

    app_number = app_data["app_number"]
    applicant_name = app_data["full_name"]
    applicant_email = app_data["email"]
    examiner = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL)

    conn = get_db()
    cursor = conn.cursor()

    if result == "PASS":
        cursor.execute("""
            UPDATE applications 
            SET status = 'PENDING_PRINTING_L1', current_stage = 'PRINTING_L1', test_result = 'PASS', updated_at = CURRENT_TIMESTAMP 
            WHERE id = ?
        """, (app_id,))
        conn.commit()
        conn.close()

        log_action(app_id, "TRACK_TEST", "PASSED", examiner, remarks or "Passed track test evaluation")

        fresh_data = get_application_by_id(app_id)
        send_approval_request_email(fresh_data["printing_l1_email"], "Printing Approval Authority (L1)", "PRINTING_L1", fresh_data)
        send_applicant_status_email(
            applicant_email, applicant_name, app_number,
            "Track Test PASSED!",
            f"Congratulations! You have passed the test track evaluation with Test Track Invigilator ({examiner}). Your request is now routed to Printing Approval Authority Level 1 ({fresh_data['printing_l1_email']}).",
            pending_with=f"Printing Approval Authority Level 1 (Print L1) — ({fresh_data['printing_l1_email']})"
        )
        flash(f"{applicant_name} marked as PASSED. Sent to Printing L1 Approver ({fresh_data['printing_l1_email']}).", "success")

    elif result == "FAIL":
        cursor.execute("""
            UPDATE applications 
            SET status = 'TEST_FAILED', current_stage = 'TERMINATED', test_result = 'FAIL', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP 
            WHERE id = ?
        """, (remarks or "Failed track driving test", app_id))
        conn.commit()
        conn.close()

        log_action(app_id, "TRACK_TEST", "FAILED", examiner, remarks or "Did not clear track evaluation")
        send_applicant_status_email(
            applicant_email, applicant_name, app_number,
            "Track Test Evaluation Not Cleared",
            f"You did not pass the track evaluation conducted by Test Track Invigilator ({examiner}). Examiner remarks: {remarks or 'Standards not met.'}",
            is_rejection=True,
            pending_with=f"Evaluated by Test Track Invigilator ({examiner})"
        )
        flash(f"{applicant_name} marked as FAILED. Applicant notified.", "warning")

    elif result == "ABSENT":
        new_attempt = (app_data.get("attempt_number") or 1) + 1
        cursor.execute("""
            UPDATE applications 
            SET status = 'TEST_ABSENT', current_stage = 'REASSIGNED_NEXT_LOT', test_result = 'ABSENT', lot_id = NULL, attempt_number = ?, updated_at = CURRENT_TIMESTAMP 
            WHERE id = ?
        """, (new_attempt, app_id))
        conn.commit()
        conn.close()

        log_action(app_id, "TRACK_TEST", "ABSENT", examiner, f"Marked absent. Auto-reassigned to Next LOT Queue (Attempt {new_attempt})")
        send_applicant_status_email(
            applicant_email, applicant_name, app_number,
            "Marked Absent - Auto Rescheduled for Next LOT",
            f"You were marked absent by Test Track Invigilator ({examiner}) for your scheduled track test. You have been automatically reassigned to the upcoming LOT batch. You will receive an automated email once the next LOT date and venue are announced.",
            pending_with=f"Test Track Invigilator — ({examiner})"
        )
        flash(f"{applicant_name} marked as ABSENT and automatically reassigned to the Next LOT Queue.", "info")

    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator/edit-evaluation", methods=["POST"])
def edit_evaluation():
    app_id = int(request.form.get("application_id"))
    new_result = request.form.get("result", "").upper() # PASS, FAIL, ABSENT
    remarks = request.form.get("remarks", "").strip()
    send_notification = request.form.get("send_email") in ["1", "true", "on", "yes"]

    app_data = get_application_by_id(app_id)
    if not app_data:
        flash("Application not found", "danger")
        return redirect(url_for("invigilator_dashboard"))

    old_result = app_data.get("test_result")
    applicant_email = app_data["email"]
    applicant_name = app_data["full_name"]
    app_number = app_data["app_number"]
    examiner_email = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL)

    conn = get_db()
    cursor = conn.cursor()

    if new_result == "PASS":
        cursor.execute("""
            UPDATE applications 
            SET status = 'PENDING_PRINTING_L1', current_stage = 'PRINTING_L1', test_result = 'PASS', updated_at = CURRENT_TIMESTAMP 
            WHERE id = ?
        """, (app_id,))
        conn.commit()
        log_action(app_id, "TRACK_TEST", "EVALUATION_MODIFIED", examiner_email, f"Result updated from {old_result} to PASS. Remarks: {remarks}")
        
        if send_notification:
            fresh = get_application_by_id(app_id)
            send_approval_request_email(fresh["printing_l1_email"], "Printing Approval Authority (L1)", "PRINTING_L1", fresh)
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "Track Test Result Updated: PASSED!",
                f"Your track test evaluation has been updated to PASS by Test Track Invigilator ({examiner_email}). Remarks: {remarks or 'Cleared evaluation.'} Your application has moved to Printing Authority Level 1 ({fresh['printing_l1_email']}).",
                pending_with=f"Printing Approval Authority Level 1 (Print L1) — ({fresh['printing_l1_email']})"
            )

    elif new_result == "FAIL":
        cursor.execute("""
            UPDATE applications 
            SET status = 'TEST_FAILED', current_stage = 'TERMINATED', test_result = 'FAIL', rejection_reason = ?, updated_at = CURRENT_TIMESTAMP 
            WHERE id = ?
        """, (remarks or "Failed track test evaluation", app_id))
        conn.commit()
        log_action(app_id, "TRACK_TEST", "EVALUATION_MODIFIED", examiner_email, f"Result updated from {old_result} to FAIL. Remarks: {remarks}")
        
        if send_notification:
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "Track Test Result Updated: Not Cleared",
                f"Your track test evaluation has been updated to Not Cleared by Test Track Invigilator ({examiner_email}). Remarks: {remarks or 'Standards not met.'}",
                is_rejection=True,
                pending_with=f"Evaluated by Test Track Invigilator ({examiner_email})"
            )

    elif new_result == "ABSENT":
        new_attempt = (app_data.get("attempt_number") or 1) + 1
        cursor.execute("""
            UPDATE applications 
            SET status = 'TEST_ABSENT', current_stage = 'REASSIGNED_NEXT_LOT', test_result = 'ABSENT', lot_id = NULL, attempt_number = ?, updated_at = CURRENT_TIMESTAMP 
            WHERE id = ?
        """, (new_attempt, app_id))
        conn.commit()
        log_action(app_id, "TRACK_TEST", "EVALUATION_MODIFIED", examiner_email, f"Result updated from {old_result} to ABSENT. Auto-requeued to next LOT.")

        if send_notification:
            send_applicant_status_email(
                applicant_email, applicant_name, app_number,
                "Track Test Result Updated: Marked Absent",
                f"Your test evaluation has been updated to Absent by Test Track Invigilator ({examiner_email}). You have been placed back into the queue for the upcoming LOT batch.",
                pending_with=f"Test Track Invigilator — ({examiner_email})"
            )

    conn.close()
    flash(f"Test evaluation for {applicant_name} updated to {new_result}." + (" Updated notification email sent." if send_notification else ""), "success")
    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator/announce-lot", methods=["POST"])
def announce_lot():
    lot_id = int(request.form.get("lot_id"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM lots WHERE id = ?", (lot_id,))
    lot = dict(cursor.fetchone())

    cursor.execute("SELECT * FROM applications WHERE lot_id = ?", (lot_id,))
    candidates = [dict(row) for row in cursor.fetchall()]

    cursor.execute("UPDATE lots SET is_announced = 1 WHERE id = ?", (lot_id,))
    conn.commit()
    conn.close()

    examiner = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL)
    count = 0
    for cand in candidates:
        send_lot_assigned_email(
            cand["email"], cand["full_name"], cand["app_number"],
            lot["lot_code"], lot["test_date"], lot["test_time"], lot["venue"],
            invigilator_email=examiner
        )
        count += 1

    flash(f"LOT '{lot['lot_code']}' announced! Schedule email dispatched to {count} participant(s).", "success")
    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator/edit-lot", methods=["POST"])
def edit_lot():
    lot_id = int(request.form.get("lot_id"))
    lot_code = request.form.get("lot_code", "").strip().upper()
    title = request.form.get("title", "").strip()
    test_date = request.form.get("test_date", "").strip()
    test_time = request.form.get("test_time", "").strip()
    venue = request.form.get("venue", "").strip()
    notes = request.form.get("notes", "").strip()

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE lots 
        SET lot_code = ?, title = ?, test_date = ?, test_time = ?, venue = ?, notes = ?
        WHERE id = ?
    """, (lot_code, title, test_date, test_time, venue, notes, lot_id))
    conn.commit()

    cursor.execute("SELECT * FROM applications WHERE lot_id = ?", (lot_id,))
    assigned_candidates = [dict(row) for row in cursor.fetchall()]
    conn.close()

    examiner = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL)
    for cand in assigned_candidates:
        send_lot_updated_email(
            cand["email"], cand["full_name"], cand["app_number"],
            lot_code, test_date, test_time, venue, notes,
            invigilator_email=examiner
        )
        log_action(cand["id"], "INVIGILATOR", "LOT_SCHEDULE_MODIFIED", examiner, f"Lot {lot_code} details updated to {test_date} at {test_time}")

    flash(f"LOT '{lot_code}' updated successfully! Notification emails dispatched to {len(assigned_candidates)} candidate(s).", "success")
    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator/delete-lot", methods=["POST"])
def delete_lot():
    lot_id = int(request.form.get("lot_id"))
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM lots WHERE id = ?", (lot_id,))
    lot_row = cursor.fetchone()
    if not lot_row:
        conn.close()
        flash("LOT not found", "warning")
        return redirect(url_for("invigilator_dashboard"))
    
    lot_code = lot_row["lot_code"]
    cursor.execute("SELECT * FROM applications WHERE lot_id = ?", (lot_id,))
    affected_candidates = [dict(row) for row in cursor.fetchall()]

    cursor.execute("""
        UPDATE applications 
        SET lot_id = NULL, status = 'ALL_APPROVED_AWAITING_LOT', current_stage = 'INVIGILATOR', updated_at = CURRENT_TIMESTAMP
        WHERE lot_id = ?
    """, (lot_id,))

    cursor.execute("DELETE FROM lots WHERE id = ?", (lot_id,))
    conn.commit()
    conn.close()

    examiner = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL)
    for cand in affected_candidates:
        send_lot_cancelled_email(cand["email"], cand["full_name"], cand["app_number"], lot_code)
        log_action(cand["id"], "INVIGILATOR", "LOT_CANCELLED", examiner, f"Lot {lot_code} was deleted; candidate re-queued for scheduling.")

    flash(f"LOT '{lot_code}' deleted. {len(affected_candidates)} candidate(s) re-queued for scheduling and notified.", "info")
    return redirect(url_for("invigilator_dashboard"))

@app.route("/invigilator/reassign-candidate-lot", methods=["POST"])
def reassign_candidate_lot():
    app_id = int(request.form.get("application_id"))
    new_lot_id = int(request.form.get("new_lot_id"))
    reason = request.form.get("reason", "").strip()

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM lots WHERE id = ?", (new_lot_id,))
    new_lot = dict(cursor.fetchone())

    cursor.execute("""
        UPDATE applications 
        SET lot_id = ?, status = 'LOT_ASSIGNED', current_stage = 'TEST_TRACK', updated_at = CURRENT_TIMESTAMP 
        WHERE id = ?
    """, (new_lot_id, app_id))
    conn.commit()
    conn.close()

    app_data = get_application_by_id(app_id)
    examiner = session.get("user_email", DEFAULT_INVIGILATOR_EMAIL)
    log_action(app_id, "INVIGILATOR", "REASSIGNED_LOT", examiner, f"Rescheduled to {new_lot['lot_code']} ({new_lot['test_date']} at {new_lot['venue']}). Reason: {reason or 'Plan change'}")

    send_lot_rescheduled_email(
        app_data["email"], app_data["full_name"], app_data["app_number"],
        new_lot["lot_code"], new_lot["test_date"], new_lot["test_time"], new_lot["venue"],
        reason=reason,
        invigilator_email=examiner
    )

    flash(f"{app_data['full_name']} rescheduled to {new_lot['lot_code']}! Reschedule notification email dispatched.", "success")
    return redirect(url_for("invigilator_dashboard"))

# ----------------- PAGE 4: CENTRAL ADMIN CONSOLE (AUTHENTICATED ONLY) -----------------

@app.route("/admin/login", methods=["POST"])
def admin_login_post():
    username = request.form.get("username", "").strip().lower()
    password = request.form.get("password", "").strip()

    # Exact required credentials: admin@renault.com / admin
    if username == "admin@renault.com" and password == "admin":
        session["is_admin"] = True
        session["admin_user"] = "admin@renault.com"
        flash("Welcome, Central Administrator!", "success")
        return redirect(url_for("admin_dashboard"))
    else:
        flash("Invalid administrator credentials. Access restricted to authorized personnel.", "danger")
        return render_template("admin_login.html")

@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    session.pop("admin_user", None)
    flash("Administrator signed out successfully.", "info")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin")
def admin_dashboard():
    # Only admin@renault.com with password 'admin' can enter
    if not session.get("is_admin"):
        return render_template("admin_login.html")

    conn = get_db()
    cursor = conn.cursor()

    search = request.args.get("search", "").strip()
    status_filter = request.args.get("status", "").strip()

    query = "SELECT * FROM applications WHERE 1=1"
    params = []

    if search:
        query += " AND (full_name LIKE ? OR email LIKE ? OR rn_number LIKE ? OR app_number LIKE ?)"
        term = f"%{search}%"
        params.extend([term, term, term, term])

    if status_filter:
        query += " AND status = ?"
        params.append(status_filter)

    query += " ORDER BY created_at DESC"
    cursor.execute(query, params)
    applications = [dict(row) for row in cursor.fetchall()]
    for app_item in applications:
        ensure_photo_on_disk(app_item)

    # Stats
    cursor.execute("SELECT COUNT(*) FROM applications")
    total_apps = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM applications WHERE current_stage IN ('GM', 'VP', 'L3', 'L4')")
    pending_approvals = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM applications WHERE current_stage IN ('INVIGILATOR', 'TEST_TRACK', 'REASSIGNED_NEXT_LOT')")
    track_queue = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM applications WHERE status = 'LICENSE_GENERATED'")
    issued_licenses = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM applications WHERE status LIKE '%REJECTED' OR status = 'TEST_FAILED'")
    rejected_count = cursor.fetchone()[0]

    conn.close()
    return render_template(
        "admin_dashboard.html",
        applications=applications,
        total_apps=total_apps,
        pending_approvals=pending_approvals,
        track_queue=track_queue,
        issued_licenses=issued_licenses,
        rejected_count=rejected_count,
        search=search,
        status_filter=status_filter
    )

@app.route("/api/test-email-error")
def api_test_email_error():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, recipient, subject, status, error_message, created_at FROM email_logs ORDER BY id DESC LIMIT 5")
    rows = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify(rows)

@app.route("/api/debug-email")
def api_debug_email():
    webhook_url = os.getenv("GMAIL_WEBHOOK_URL", "").strip().strip('"').strip("'")
    return jsonify({
        "webhook_configured": bool(webhook_url),
        "webhook_preview": (webhook_url[:30] + "...") if webhook_url else "NOT_SET",
        "email_provider": EMAIL_PROVIDER,
        "gmail_user": GMAIL_USER,
        "commit": "52d841d-debug"
    })

@app.route("/api/check-webhook-response")
def check_webhook_response():
    webhook_url = os.getenv("GMAIL_WEBHOOK_URL", "").strip().strip('"').strip("'")
    if not webhook_url:
        return jsonify({"error": "No GMAIL_WEBHOOK_URL configured"})
    try:
        import requests
        payload = {
            "to": "vishwamurugan24@gmail.com",
            "subject": "System Diagnostics Quota Test",
            "html": "<p>Diagnostics test to verify Google Apps Script response.</p>"
        }
        resp = requests.post(webhook_url, json=payload, timeout=20, allow_redirects=True)
        return jsonify({
            "status_code": resp.status_code,
            "response_text": resp.text
        })
    except Exception as e:
        return jsonify({"exception": str(e)})

@app.route("/admin/outbox")
def email_outbox():
    if not session.get("is_admin"):
        return render_template("admin_login.html")

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM email_logs ORDER BY created_at DESC LIMIT 100")
    logs = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return render_template("outbox.html", logs=logs, email_provider=EMAIL_PROVIDER)

@app.route("/admin/resend-email/<int:log_id>", methods=["POST"])
def resend_email(log_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_dashboard"))

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM email_logs WHERE id = ?", (log_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        from email_service import send_email
        send_email(row["recipient"], row["subject"], row["body_html"])
        flash(f"Email re-sent to {row['recipient']}!", "success")
    return redirect(url_for("email_outbox"))

@app.route("/admin/delete-application/<int:app_id>", methods=["POST"])
def admin_delete_application(app_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_dashboard"))

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT app_number, full_name, photo_filename FROM applications WHERE id = ?", (app_id,))
    row = cursor.fetchone()
    app_num = row["app_number"] if row else f"#{app_id}"
    photo_file = row["photo_filename"] if row else None

    cursor.execute("DELETE FROM action_logs WHERE application_id = ?", (app_id,))
    cursor.execute("DELETE FROM approval_tokens WHERE application_id = ?", (app_id,))
    cursor.execute("DELETE FROM applications WHERE id = ?", (app_id,))
    conn.commit()
    conn.close()

    # Also clean up any cached local files on disk
    if photo_file:
        try:
            (UPLOAD_DIR / photo_file).unlink(missing_ok=True)
        except Exception:
            pass
    try:
        (LICENSE_DIR / f"license_{app_num}.png").unlink(missing_ok=True)
        (LICENSE_DIR / f"license_{app_num}.pdf").unlink(missing_ok=True)
    except Exception:
        pass
    flash(f"Application {app_num} permanently deleted.", "info")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/clear-test-data", methods=["POST"])
def clear_test_data():
    if not session.get("is_admin"):
        return redirect(url_for("admin_dashboard"))

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        DELETE FROM applications 
        WHERE (app_number IN ('RN-DL-2611-7892', 'RN-DL-2611-3941', 'RN-DL-2611-96BC', 'RN-DL-2611-867C')
           OR full_name LIKE '%Test%' 
           OR full_name LIKE '%Candidate%'
           OR email LIKE '%dummy%')
           AND app_number != 'RN-DL-2611-3AA1'
    """)
    deleted_count = cursor.rowcount
    cursor.execute("DELETE FROM action_logs WHERE application_id NOT IN (SELECT id FROM applications)")
    cursor.execute("DELETE FROM approval_tokens WHERE application_id NOT IN (SELECT id FROM applications)")
    conn.commit()
    conn.close()
    flash(f"Test dummy records have been successfully removed ({deleted_count} record(s) cleaned)!", "info")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/download-db")
def admin_download_db():
    if not session.get("is_admin"):
        return redirect(url_for("admin_dashboard"))
    if os.path.exists(DB_PATH):
        return send_file(DB_PATH, as_attachment=True, download_name="renault_license_backup.db")
    flash("Database file not found on disk.", "warning")
    return redirect(url_for("admin_dashboard"))

# ----------------- LOGIN / ROLE SWITCHER -----------------

@app.route("/login")
def login_selector():
    return redirect(url_for("approvals_portal"))

# ----------------- LICENSE VIEW / DOWNLOAD -----------------

@app.route("/license/<app_number>")
def view_license(app_number):
    app_data = get_application_by_number(app_number)
    if not app_data or not app_data.get("license_number"):
        flash("Driving license not yet issued for this application.", "warning")
        return redirect(url_for("apply", tab="track", app_number=app_number))
    ensure_license_files_on_disk(app_data)
    return render_template("license_view.html", app_data=app_data)

@app.route("/download/pdf/<app_number>")
def download_pdf(app_number):
    app_data = get_application_by_number(app_number)
    if not app_data or not app_data.get("license_number"):
        flash("Driving license not yet issued for this application.", "warning")
        return redirect(url_for("apply", tab="track", app_number=app_number))

    _, pdf_path = ensure_license_files_on_disk(app_data)
    if not pdf_path or not os.path.exists(pdf_path):
        flash("PDF certificate is temporarily unavailable. Please try again in a moment.", "danger")
        return redirect(url_for("apply", tab="track", app_number=app_number))

    return send_file(
        pdf_path,
        as_attachment=True,
        download_name=f"Renault_Driving_License_{app_data['license_number']}.pdf"
    )

@app.route("/download/card/<app_number>")
def download_card(app_number):
    app_data = get_application_by_number(app_number)
    if not app_data or not app_data.get("license_number"):
        flash("License card image not yet issued for this application.", "warning")
        return redirect(url_for("apply", tab="track", app_number=app_number))

    img_path, _ = ensure_license_files_on_disk(app_data)
    if not img_path or not os.path.exists(img_path):
        flash("License card image is temporarily unavailable. Please try again in a moment.", "danger")
        return redirect(url_for("apply", tab="track", app_number=app_number))

    as_attachment = request.args.get("download") in ["1", "true", "yes"]
    return send_file(
        img_path,
        as_attachment=as_attachment,
        download_name=f"Renault_Driving_License_{app_data['license_number']}.png",
        mimetype="image/png"
    )

if __name__ == "__main__":
    print(f"Starting Renault Plant Driving License Portal on http://{HOST}:{PORT}")
    app.run(host=HOST, port=PORT, debug=True)
