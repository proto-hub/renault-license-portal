import smtplib
import uuid
import datetime
import os
import base64
import threading
import requests
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from pathlib import Path

from config import (
    EMAIL_PROVIDER,
    GMAIL_SMTP_SERVER, GMAIL_SMTP_PORT, GMAIL_USER, GMAIL_APP_PASSWORD,
    OUTLOOK_SMTP_SERVER, OUTLOOK_SMTP_PORT, OUTLOOK_USER, OUTLOOK_PASSWORD,
    APP_BASE_URL, ENABLE_EMAIL_MOCK_FALLBACK
)
from database import get_db

def create_action_token(application_id: int, stage: str, action: str):
    """
    Generates a secure single-use token for email approval/rejection.
    """
    token = str(uuid.uuid4()).replace("-", "")
    expires_at = datetime.datetime.now() + datetime.timedelta(days=7)
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO approval_tokens (token, application_id, stage, action, used, expires_at)
        VALUES (?, ?, ?, ?, 0, ?)
    """, (token, application_id, stage, action, expires_at))
    conn.commit()
    conn.close()
    return token

def record_email_log(recipient: str, subject: str, body_html: str, status: str, error_msg: str = ""):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO email_logs (recipient, subject, body_html, status, error_message)
        VALUES (?, ?, ?, ?, ?)
    """, (recipient, subject, body_html, status, error_msg))
    conn.commit()
    conn.close()

def _send_email_worker(recipient: str, subject: str, html_content: str, attachment_path: str = None):
    """
    Internal worker that delivers email via Google Apps Script Webhook (Port 443 HTTPS) or SMTP.
    """
    # 1. First priority: Check if Google Apps Script Webhook is configured (bypasses Render SMTP port block via HTTPS Port 443)
    webhook_url = os.getenv("GMAIL_WEBHOOK_URL", "").strip().strip('"').strip("'")
    if webhook_url:
        try:
            payload = {
                "to": recipient,
                "subject": subject,
                "html": html_content
            }
            if attachment_path and Path(attachment_path).exists():
                with open(attachment_path, "rb") as f:
                    payload["attachment_base64"] = base64.b64encode(f.read()).decode("utf-8")
                    payload["attachment_name"] = Path(attachment_path).name

            resp = requests.post(webhook_url, json=payload, timeout=25, allow_redirects=True)
            resp_body = resp.text.strip()
            # Google Apps Script returns status: success or status: error in JSON, or throws an HTML exception
            is_error = (
                resp.status_code not in [200, 201, 302]
                or "error" in resp_body.lower()
                or "exception" in resp_body.lower()
                or "quota" in resp_body.lower()
                or "service invoked too many times" in resp_body.lower()
            )

            if not is_error:
                print(f"[HTTPS WEBHOOK SENT] to {recipient} via Google Apps Script")
                record_email_log(recipient, subject, html_content, "SENT")
                return True, "Email sent successfully via Google Apps Script Webhook"
            else:
                err_msg = f"Webhook error (HTTP {resp.status_code}): {resp_body[:300]}"
                print(f"[WEBHOOK WARNING] {err_msg}")
                record_email_log(recipient, subject, html_content, "FAILED", err_msg)
                return False, err_msg
        except Exception as e:
            err_msg = f"Webhook Exception: {str(e)}"
            print(f"[WEBHOOK ERROR] {err_msg}")
            record_email_log(recipient, subject, html_content, "FAILED", err_msg)
            return False, err_msg

    # 2. Direct SMTP Fallback (for local development or paid tier)
    is_live = False
    sender_email = ""
    smtp_server = ""
    smtp_port = 587
    smtp_user = ""
    smtp_password = ""

    if EMAIL_PROVIDER == "gmail" and GMAIL_USER and GMAIL_APP_PASSWORD:
        sender_email = GMAIL_USER
        smtp_server = GMAIL_SMTP_SERVER
        smtp_port = GMAIL_SMTP_PORT
        smtp_user = GMAIL_USER
        smtp_password = GMAIL_APP_PASSWORD
        is_live = True
    elif EMAIL_PROVIDER == "outlook" and OUTLOOK_USER and OUTLOOK_PASSWORD:
        sender_email = OUTLOOK_USER
        smtp_server = OUTLOOK_SMTP_SERVER
        smtp_port = OUTLOOK_SMTP_PORT
        smtp_user = OUTLOOK_USER
        smtp_password = OUTLOOK_PASSWORD
        is_live = True

    if not is_live:
        # Save to mock log and print
        print(f"[MOCK EMAIL to {recipient}] Subject: {subject}")
        record_email_log(recipient, subject, html_content, "MOCK_DISPATCHED", "Email logged in system outbox (live SMTP credentials not configured).")
        return True, "Mock email dispatched and logged to outbox"

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = f"Renault Plant Track Admin <{sender_email}>"
        msg["To"] = recipient
        msg["Subject"] = subject

        msg.attach(MIMEText(html_content, "html"))

        if attachment_path and Path(attachment_path).exists():
            file_path = Path(attachment_path)
            with open(file_path, "rb") as f:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f"attachment; filename={file_path.name}")
            msg.attach(part)

        with smtplib.SMTP(smtp_server, smtp_port, timeout=10) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)

        record_email_log(recipient, subject, html_content, "SENT")
        return True, "Email sent successfully"
    except Exception as e:
        error_str = str(e)
        print(f"Error sending email to {recipient}: {error_str}")
        record_email_log(recipient, subject, html_content, "FAILED", error_str)
        return False, error_str

def send_email(recipient: str, subject: str, html_content: str, attachment_path: str = None):
    """
    Asynchronous non-blocking email dispatcher. Returns instantly (<0.01s) so the web UI never freezes or times out.
    """
    t = threading.Thread(
        target=_send_email_worker,
        args=(recipient, subject, html_content, attachment_path),
        daemon=True
    )
    t.start()
    return True, "Email queued for background dispatch"

# ----------------- EMAIL TEMPLATE GENERATORS -----------------

def get_base_email_wrapper(title: str, content: str):
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <style>
            body {{ font-family: 'NouvelR', 'Segoe UI', Arial, sans-serif; background-color: #ffffff; margin: 0; padding: 20px; color: #000000; }}
            .container {{ max-width: 620px; margin: 0 auto; background: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.05); border: 1px solid #e5e7eb; border-top: 5px solid #FFCC00; }}
            .header {{ background-color: #ffffff; color: #000000; padding: 20px 24px; text-align: left; border-bottom: 1px solid #e5e7eb; }}
            .header h1 {{ margin: 0; font-size: 20px; color: #000000; font-weight: 800; letter-spacing: 0.5px; }}
            .header p {{ margin: 4px 0 0; font-size: 13px; color: #555555; }}
            .body-content {{ padding: 24px; color: #000000; line-height: 1.6; font-size: 14px; background: #ffffff; }}
            .card {{ background-color: #ffffff; border: 1px solid #e5e7eb; border-radius: 6px; padding: 16px; margin: 16px 0; }}
            .btn {{ display: inline-block; padding: 12px 24px; font-size: 14px; font-weight: bold; text-decoration: none; border-radius: 6px; margin-right: 12px; margin-top: 10px; color: #ffffff !important; }}
            .btn-approve {{ background-color: #10b981; }}
            .btn-reject {{ background-color: #ef4444; }}
            .btn-view {{ background-color: #2563eb; }}
            .info-table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
            .info-table td {{ padding: 6px 8px; font-size: 13px; border-bottom: 1px solid #e5e7eb; color: #000000; }}
            .info-table td.label {{ font-weight: 700; color: #374151; width: 38%; }}
            .footer {{ background-color: #ffffff; padding: 16px 24px; text-align: center; font-size: 12px; color: #6b7280; border-top: 1px solid #e5e7eb; }}
            .badge {{ display: inline-block; padding: 4px 10px; border-radius: 12px; font-size: 12px; font-weight: bold; background: #fef3c7; color: #92400e; border: 1px solid #fde68a; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <table style="width: 100%; border-collapse: collapse;">
                    <tr>
                        <td style="width: 48px; vertical-align: middle; padding-right: 14px;">
                            <img src="{APP_BASE_URL}/static/img/renault_emblem_black.png" alt="Renault" style="width: 40px; height: auto; display: block;" />
                        </td>
                        <td style="vertical-align: middle;">
                            <h1 style="margin: 0; font-size: 20px; color: #000000; font-weight: 800; letter-spacing: 0.5px;">RENAULT GROUP</h1>
                            <p style="margin: 3px 0 0; font-size: 13px; color: #555555;">Testing Track Driving License Portal</p>
                        </td>
                    </tr>
                </table>
            </div>
            <div class="body-content">
                <h2 style="font-size: 18px; color: #111827; margin-top: 0;">{title}</h2>
                {content}
            </div>
            <div class="footer">
                <p>This is an automated notification from the Renault Group Plant Driving License System.</p>
                <p>&copy; 2026 Renault Group. All rights reserved.</p>
            </div>
        </div>
    </body>
    </html>
    """

def get_applicant_summary_html(app_data: dict):
    photo_html = ""
    if app_data.get("photo_filename"):
        photo_url = f"{APP_BASE_URL}/static/uploads/{app_data['photo_filename']}"
        photo_html = f"""
        <div style="text-align: center; margin-bottom: 15px;">
            <img src="{photo_url}" alt="Applicant Photo" style="width: 100px; height: 110px; object-fit: cover; border-radius: 4px; border: 2px solid #FFCC00;" />
        </div>
        """
    return f"""
    <div class="card">
        {photo_html}
        <table class="info-table">
            <tr><td class="label">Application No:</td><td><strong>{app_data.get('app_number', '-')}</strong></td></tr>
            <tr><td class="label">Full Name:</td><td>{app_data.get('full_name', '-')}</td></tr>
            <tr><td class="label">Email:</td><td>{app_data.get('email', '-')}</td></tr>
            <tr><td class="label">RN Number:</td><td>{app_data.get('rn_number', '-')}</td></tr>
            <tr><td class="label">Blood Group:</td><td><strong>{app_data.get('blood_group', '-')}</strong></td></tr>
            <tr><td class="label">Contact No:</td><td>{app_data.get('contact_number', '-')}</td></tr>
            <tr><td class="label">State DL No:</td><td>{app_data.get('state_dl_number', '-')}</td></tr>
        </table>
    </div>
    """

# 1. Approval Request to Manager (GM, VP, L3, L4, Printing L1, Printing L2)
def send_approval_request_email(approver_email: str, approver_role: str, stage_key: str, app_data: dict):
    token_approve = create_action_token(app_data["id"], stage_key, "APPROVE")
    token_reject = create_action_token(app_data["id"], stage_key, "REJECT")

    approve_url = f"{APP_BASE_URL}/action/decision?token={token_approve}"
    reject_url = f"{APP_BASE_URL}/action/decision?token={token_reject}"
    portal_url = f"{APP_BASE_URL}/approvals"

    subject = f"ACTION REQUIRED: Renault Track License Approval [{approver_role}] - {app_data['full_name']} ({app_data['app_number']})"
    
    content = f"""
    <p>Dear <strong>{approver_role}</strong>,</p>
    <p>A driving license authorization request for the <strong>Renault Group Testing Track</strong> requires your review and approval.</p>
    
    {get_applicant_summary_html(app_data)}

    <p style="margin-top: 20px;"><strong>Please review the applicant details above and select your decision:</strong></p>
    <div style="margin: 20px 0;">
        <a href="{approve_url}" class="btn btn-approve">✓ APPROVE REQUEST</a>
        <a href="{reject_url}" class="btn btn-reject">✗ REJECT REQUEST</a>
    </div>
    <p style="font-size: 12px; color: #6b7280;">You can also log in to the <a href="{portal_url}">Renault Approvals Dashboard</a> to review all pending requests.</p>
    """

    body = get_base_email_wrapper(f"Testing Track License Approval - {approver_role}", content)
    return send_email(approver_email, subject, body)

# 2. Status Updates to Applicant
def send_applicant_status_email(applicant_email: str, applicant_name: str, app_number: str, status_title: str, message: str, is_rejection: bool = False, pending_with: str = None):
    subject = f"{'ALERT' if is_rejection else 'UPDATE'}: Renault Track License ({app_number}) - {status_title}"
    alert_color = "#ef4444" if is_rejection else "#10b981"
    
    pending_block = ""
    if pending_with:
        pending_block = f"""
        <div style="margin-top: 14px; padding: 10px 14px; background: #ffffff; border: 1.5px solid {'#f87171' if is_rejection else '#34d399'}; border-radius: 6px;">
            <span style="font-size: 11px; font-weight: 800; color: #4b5563; text-transform: uppercase; letter-spacing: 0.5px; display: block;">
                {'Decision Authority' if is_rejection else 'Currently Pending Authority / Next Step'}:
            </span>
            <span style="font-size: 14px; font-weight: 800; color: #111827; display: block; margin-top: 3px;">
                {pending_with}
            </span>
        </div>
        """

    content = f"""
    <p>Dear <strong>{applicant_name}</strong>,</p>
    <div style="padding: 16px 20px; background-color: {'#fee2e2' if is_rejection else '#ecfdf5'}; border-left: 5px solid {alert_color}; border-radius: 6px; margin: 16px 0;">
        <strong style="color: {alert_color}; font-size: 16px;">{status_title}</strong>
        <p style="margin: 8px 0 0 0; color: #1f2937; line-height: 1.6; font-size: 14px;">{message}</p>
        {pending_block}
    </div>
    <p>You can track the live progress and review your lifecycle progression at any time:</p>
    <a href="{APP_BASE_URL}/apply?tab=track&app_number={app_number}" class="btn btn-view">Track Application Status</a>
    """

    body = get_base_email_wrapper("Application Status Update", content)
    return send_email(applicant_email, subject, body)

# 3. Notification to Invigilator to schedule LOT
def send_invigilator_new_candidate_email(invigilator_email: str, app_data: dict):
    subject = f"NEW CANDIDATE CLEARED: Ready for LOT Scheduling - {app_data['full_name']} ({app_data['app_number']})"
    content = f"""
    <p>Dear <strong>Test Track Invigilator</strong>,</p>
    <p>The following applicant has cleared all 4 levels of management approvals (GM, VP, L3, L4) and is now ready to be assigned to a <strong>Testing Track LOT</strong>.</p>
    {get_applicant_summary_html(app_data)}
    <p>Please open the Invigilator Dashboard to assign this candidate to an upcoming LOT schedule.</p>
    <a href="{APP_BASE_URL}/invigilator" class="btn btn-view">Open Invigilator Portal</a>
    """
    body = get_base_email_wrapper("Track Test Scheduling Required", content)
    return send_email(invigilator_email, subject, body)

# 4. LOT schedule notification to Applicant
def send_lot_assigned_email(applicant_email: str, applicant_name: str, app_number: str, lot_code: str, lot_date: str, lot_time: str, venue: str, invigilator_email: str = None):
    from config import DEFAULT_INVIGILATOR_EMAIL
    inv_contact = invigilator_email or DEFAULT_INVIGILATOR_EMAIL
    subject = f"TEST SCHEDULED: Renault Testing Track Driving Evaluation - {lot_code}"
    content = f"""
    <p>Dear <strong>{applicant_name}</strong>,</p>
    <p>Your driving evaluation test on the Renault Group Testing Track has been scheduled. Please find your LOT details below:</p>
    
    <div class="card">
        <table class="info-table">
            <tr><td class="label">LOT Batch Code:</td><td><strong><span class="badge">{lot_code}</span></strong></td></tr>
            <tr><td class="label">Test Date:</td><td><strong>{lot_date}</strong></td></tr>
            <tr><td class="label">Reporting Time:</td><td><strong>{lot_time}</strong></td></tr>
            <tr><td class="label">Track Venue:</td><td><strong>{venue}</strong></td></tr>
            <tr><td class="label">Test Invigilator:</td><td><strong>Test Track Invigilator ({inv_contact})</strong></td></tr>
        </table>
    </div>

    <p><strong>Instructions for Test Track Evaluation:</strong></p>
    <ul>
        <li>Please report 15 minutes before your scheduled slot.</li>
        <li>Carry your Renault Employee ID Card and original State Driving License.</li>
        <li>Wear standard plant safety footwear and follow track safety guidelines.</li>
        <li>For any questions, reach out to the Test Track Invigilator at <strong>{inv_contact}</strong>.</li>
    </ul>
    <a href="{APP_BASE_URL}/apply?tab=track&app_number={app_number}" class="btn btn-view">View Live Schedule</a>
    """
    body = get_base_email_wrapper("Track Test LOT Assignment", content)
    return send_email(applicant_email, subject, body)

# 4b. Reschedule Email when candidate is moved to another LOT
def send_lot_rescheduled_email(applicant_email: str, applicant_name: str, app_number: str, new_lot_code: str, lot_date: str, lot_time: str, venue: str, reason: str = "", invigilator_email: str = None):
    from config import DEFAULT_INVIGILATOR_EMAIL
    inv_contact = invigilator_email or DEFAULT_INVIGILATOR_EMAIL
    subject = f"SCHEDULE UPDATE: Your Renault Testing Track Test has been Rescheduled ({new_lot_code})"
    content = f"""
    <p>Dear <strong>{applicant_name}</strong>,</p>
    <div style="padding: 12px 16px; background-color: #fef3c7; border-left: 4px solid #f59e0b; border-radius: 4px; margin: 16px 0;">
        <strong style="color: #b45309; font-size: 15px;">Change of Schedule Notice</strong>
        <p style="margin: 6px 0 0 0; color: #1f2937;">
            Please note that due to an operational update, your driving evaluation on the Renault Testing Track has been <strong>rescheduled to a new LOT batch</strong>.
            {f'<br><em>Note: {reason}</em>' if reason else ''}
        </p>
    </div>

    <div class="card">
        <table class="info-table">
            <tr><td class="label">New LOT Batch:</td><td><strong><span class="badge">{new_lot_code}</span></strong></td></tr>
            <tr><td class="label">New Test Date:</td><td><strong>{lot_date}</strong></td></tr>
            <tr><td class="label">New Reporting Time:</td><td><strong>{lot_time}</strong></td></tr>
            <tr><td class="label">Track Venue:</td><td><strong>{venue}</strong></td></tr>
            <tr><td class="label">Test Invigilator:</td><td><strong>Test Track Invigilator ({inv_contact})</strong></td></tr>
        </table>
    </div>

    <p>Please report 15 minutes before the updated reporting time with your original State DL and Renault Employee ID.</p>
    <a href="{APP_BASE_URL}/apply?tab=track&app_number={app_number}" class="btn btn-view">View Updated Schedule</a>
    """
    body = get_base_email_wrapper("Track Test Reschedule Notice", content)
    return send_email(applicant_email, subject, body)

# 4c. Notification when LOT timing/date is modified by Invigilator
def send_lot_updated_email(applicant_email: str, applicant_name: str, app_number: str, lot_code: str, lot_date: str, lot_time: str, venue: str, notes: str = "", invigilator_email: str = None):
    from config import DEFAULT_INVIGILATOR_EMAIL
    inv_contact = invigilator_email or DEFAULT_INVIGILATOR_EMAIL
    subject = f"IMPORTANT NOTICE: Schedule Updated for Renault Track {lot_code}"
    content = f"""
    <p>Dear <strong>{applicant_name}</strong>,</p>
    <div style="padding: 12px 16px; background-color: #eff6ff; border-left: 4px solid #3b82f6; border-radius: 4px; margin: 16px 0;">
        <strong style="color: #1d4ed8; font-size: 15px;">Test Track Session Schedule Modified</strong>
        <p style="margin: 6px 0 0 0; color: #1f2937;">
            The Test Track Invigilator ({inv_contact}) has updated the timing or venue details for your test session in <strong>{lot_code}</strong>.
        </p>
    </div>

    <div class="card">
        <table class="info-table">
            <tr><td class="label">LOT Batch:</td><td><strong><span class="badge">{lot_code}</span></strong></td></tr>
            <tr><td class="label">Updated Date:</td><td><strong>{lot_date}</strong></td></tr>
            <tr><td class="label">Updated Time:</td><td><strong>{lot_time}</strong></td></tr>
            <tr><td class="label">Venue:</td><td><strong>{venue}</strong></td></tr>
            <tr><td class="label">Test Invigilator:</td><td><strong>Test Track Invigilator ({inv_contact})</strong></td></tr>
            {f'<tr><td class="label">Instructions:</td><td>{notes}</td></tr>' if notes else ''}
        </table>
    </div>

    <a href="{APP_BASE_URL}/apply?tab=track&app_number={app_number}" class="btn btn-view">Check Live Status</a>
    """
    body = get_base_email_wrapper("Schedule Modification Notice", content)
    return send_email(applicant_email, subject, body)
    subject = f"IMPORTANT NOTICE: Schedule Updated for Renault Track {lot_code}"
    content = f"""
    <p>Dear <strong>{applicant_name}</strong>,</p>
    <div style="padding: 12px 16px; background-color: #eff6ff; border-left: 4px solid #3b82f6; border-radius: 4px; margin: 16px 0;">
        <strong style="color: #1d4ed8; font-size: 15px;">Test Track Session Schedule Modified</strong>
        <p style="margin: 6px 0 0 0; color: #1f2937;">
            The Invigilator has updated the timing or venue details for your test session in <strong>{lot_code}</strong>.
        </p>
    </div>

    <div class="card">
        <table class="info-table">
            <tr><td class="label">LOT Batch:</td><td><strong><span class="badge">{lot_code}</span></strong></td></tr>
            <tr><td class="label">Updated Date:</td><td><strong>{lot_date}</strong></td></tr>
            <tr><td class="label">Updated Time:</td><td><strong>{lot_time}</strong></td></tr>
            <tr><td class="label">Venue:</td><td><strong>{venue}</strong></td></tr>
            {f'<tr><td class="label">Instructions:</td><td>{notes}</td></tr>' if notes else ''}
        </table>
    </div>

    <a href="{APP_BASE_URL}/track?app_number={app_number}" class="btn btn-view">Check Live Status</a>
    """
    body = get_base_email_wrapper("Schedule Modification Notice", content)
    return send_email(applicant_email, subject, body)

# 4d. Notification when LOT is cancelled
def send_lot_cancelled_email(applicant_email: str, applicant_name: str, app_number: str, lot_code: str):
    subject = f"NOTICE: Renault Track Batch {lot_code} Cancelled - You will be Rescheduled"
    content = f"""
    <p>Dear <strong>{applicant_name}</strong>,</p>
    <p>Please be advised that your scheduled test batch <strong>{lot_code}</strong> has been cancelled or reorganised by the Test Track Invigilator.</p>
    <p>Your application remains fully approved and has been placed back in the scheduling queue. You will be automatically notified as soon as a new slot is assigned.</p>
    <a href="{APP_BASE_URL}/track?app_number={app_number}" class="btn btn-view">Track Application</a>
    """
    body = get_base_email_wrapper("Session Cancellation Notice", content)
    return send_email(applicant_email, subject, body)

# 5. Final License Delivery Email with Attachment
def send_license_issued_email(applicant_email: str, applicant_name: str, app_number: str, license_number: str, license_file_path: str, approvers_info: dict = None):
    subject = f"CONGRATULATIONS: Your Renault Plant Driving License is Ready! ({license_number})"
    
    approver_rows = ""
    if approvers_info:
        if approvers_info.get("printing_l1"):
            approver_rows += f'<tr><td class="label">Printing L1 Sign-off:</td><td>{approvers_info["printing_l1"]}</td></tr>'
        if approvers_info.get("printing_l2"):
            approver_rows += f'<tr><td class="label">Printing L2 Sign-off:</td><td>{approvers_info["printing_l2"]}</td></tr>'

    content = f"""
    <p>Dear <strong>{applicant_name}</strong>,</p>
    <p>Congratulations! All test track evaluations and printing authorizations (Level 1 & Level 2) have been successfully completed.</p>
    <p>Your official <strong>Renault Group Plant Driving License</strong> has been generated and is attached to this email.</p>
    
    <div class="card" style="border-left: 4px solid #FFCC00;">
        <table class="info-table">
            <tr><td class="label">Plant License ID:</td><td><strong>{license_number}</strong></td></tr>
            <tr><td class="label">Application No:</td><td>{app_number}</td></tr>
            <tr><td class="label">Status:</td><td><strong style="color: #10b981;">ACTIVE & ISSUED</strong></td></tr>
            {approver_rows}
        </table>
    </div>
    
    <p>A digital copy is attached to this email. You can also log into the portal to view or re-download your digital license card at any time.</p>
    <a href="{APP_BASE_URL}/apply?tab=track&app_number={app_number}" class="btn btn-view">View Digital License</a>
    """
    body = get_base_email_wrapper("Renault Plant Driving License Issued", content)
    return send_email(applicant_email, subject, body, attachment_path=license_file_path)

# 6. OTP Verification Email for Password Setup & Reset
def send_otp_email(recipient_email: str, otp_code: str, purpose: str = "Password Setup"):
    subject = f"SECURITY CODE: Your Renault Portal Verification Code is {otp_code}"
    content = f"""
    <p>Dear Renault Authority,</p>
    <p>You have requested a verification code for <strong>{purpose}</strong> on the Renault Group Testing Track Driving License Portal.</p>
    
    <div style="text-align: center; margin: 25px 0;">
        <span style="display: inline-block; font-size: 32px; font-weight: 900; letter-spacing: 6px; color: #000000; background-color: #fef3c7; border: 2px dashed #FFCC00; padding: 12px 28px; border-radius: 8px;">
            {otp_code}
        </span>
        <p style="font-size: 12px; color: #6b7280; margin-top: 8px;">This verification code is valid for <strong>10 minutes</strong>.</p>
    </div>

    <p style="font-size: 13px; color: #4b5563;">If you did not initiate this request, please disregard this email.</p>
    """
    body = get_base_email_wrapper("Security Verification Code", content)
    return send_email(recipient_email, subject, body)
