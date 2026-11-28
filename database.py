import os
import sqlite3
import datetime
from pathlib import Path
from config import DB_PATH, BASE_DIR

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cursor = conn.cursor()

    # Users table for secure Approver & Invigilator logins
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT DEFAULT 'APPROVER',
        full_name TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # OTP codes table for password creation & reset
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS otp_codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT NOT NULL,
        code TEXT NOT NULL,
        purpose TEXT NOT NULL,
        used INTEGER DEFAULT 0,
        expires_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # Applications table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS applications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        app_number TEXT UNIQUE NOT NULL,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL,
        rn_number TEXT NOT NULL,
        blood_group TEXT NOT NULL,
        contact_number TEXT NOT NULL,
        state_dl_number TEXT NOT NULL,
        photo_filename TEXT NOT NULL,
        gm_email TEXT NOT NULL,
        vp_email TEXT NOT NULL,
        l3_email TEXT NOT NULL,
        l4_email TEXT NOT NULL,
        printing_l1_email TEXT NOT NULL,
        printing_l2_email TEXT NOT NULL,
        status TEXT NOT NULL,
        current_stage TEXT NOT NULL,
        lot_id INTEGER,
        attempt_number INTEGER DEFAULT 1,
        test_result TEXT,
        license_number TEXT,
        license_pdf_path TEXT,
        license_img_path TEXT,
        rejection_reason TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lot_id) REFERENCES lots(id)
    );
    """)

    # Lots table (Track testing batches)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS lots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lot_code TEXT UNIQUE NOT NULL,
        title TEXT NOT NULL,
        test_date TEXT NOT NULL,
        test_time TEXT NOT NULL,
        venue TEXT NOT NULL,
        invigilator_email TEXT NOT NULL,
        is_announced INTEGER DEFAULT 0,
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # Approval Tokens (for 1-click tokenized approve/reject from email)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS approval_tokens (
        token TEXT PRIMARY KEY,
        application_id INTEGER NOT NULL,
        stage TEXT NOT NULL,
        action TEXT NOT NULL,
        used INTEGER DEFAULT 0,
        expires_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (application_id) REFERENCES applications(id)
    );
    """)

    # Audit & Action History logs
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS action_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        application_id INTEGER NOT NULL,
        stage TEXT NOT NULL,
        action TEXT NOT NULL,
        actor_email TEXT,
        remarks TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (application_id) REFERENCES applications(id)
    );
    """)

    # Email Outbox Log (tracks all emails dispatched or simulated)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS email_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipient TEXT NOT NULL,
        subject TEXT NOT NULL,
        body_html TEXT NOT NULL,
        status TEXT NOT NULL,
        error_message TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # Ensure permanent verified candidate record is always preserved across all deploys
    seed_permanent_records(conn)

    conn.commit()
    conn.close()
    print("Database initialized successfully at", DB_PATH)

def seed_permanent_records(conn):
    cursor = conn.cursor()
    license_img = "static/licenses/license_RN-DL-2611-3AA1.png"
    license_pdf = "static/licenses/license_RN-DL-2611-3AA1.pdf"

    cursor.execute("SELECT id FROM applications WHERE app_number = 'RN-DL-2611-3AA1'")
    existing = cursor.fetchone()
    if not existing:
        cursor.execute("""
            INSERT INTO applications (
                app_number, full_name, email, rn_number, blood_group, contact_number, state_dl_number,
                photo_filename, gm_email, vp_email, l3_email, l4_email, printing_l1_email, printing_l2_email,
                status, current_stage, attempt_number, test_result, license_number, license_pdf_path, license_img_path,
                created_at, updated_at
            ) VALUES (
                'RN-DL-2611-3AA1', 'Vishwa M', 'vishwa.mv2003@gmail.com', 'RN22211', 'O+VE', '9876543210', 'TN-07-2022-0045812',
                'vishwa_m_photo.jpg', 'vishwamurugan24@gmail.com', 'vijaykrish0071@gmail.com', 'safety@renault.com', 'medical@renault.com',
                'print.l1@renault.com', 'print.l2@renault.com', 'LICENSE_GENERATED', 'COMPLETED', 1, 'PASS',
                'RN-LIC-2026-3AA1', ?, ?, '2026-11-28 14:00:00', '2026-11-28 14:20:00'
            )
        """, (license_pdf, license_img))
        app_id = cursor.lastrowid

        audit_entries = [
            (app_id, 'APPLICATION', 'SUBMITTED', 'vishwa.mv2003@gmail.com', 'Driving license authorization application submitted successfully'),
            (app_id, 'GM', 'APPROVED', 'vishwamurugan24@gmail.com', 'General Manager approval granted'),
            (app_id, 'VP', 'APPROVED', 'vijaykrish0071@gmail.com', 'Vice President Level 2 escalation approval granted'),
            (app_id, 'SAFETY', 'APPROVED', 'safety@renault.com', 'Plant safety compliance and rules cleared'),
            (app_id, 'MEDICAL', 'APPROVED', 'medical@renault.com', 'Vision test and medical fitness certified'),
            (app_id, 'TRACK_TEST', 'PASS', 'invigilator@renault.com', 'Practical track test completed with grade PASS'),
            (app_id, 'PRINTING_L1', 'APPROVED', 'print.l1@renault.com', 'Driver license authorization dossier verified'),
            (app_id, 'PRINTING_L2', 'APPROVED', 'print.l2@renault.com', 'Final executive dispatch and badge printing authorized'),
            (app_id, 'COMPLETED', 'LICENSE_ISSUED', 'system@renault.com', 'Permanent Plant Driving License RN-LIC-2026-3AA1 issued and delivered')
        ]
        for entry in audit_entries:
            cursor.execute("""
                INSERT INTO action_logs (application_id, stage, action, actor_email, remarks)
                VALUES (?, ?, ?, ?, ?)
            """, entry)
        conn.commit()
        print("Permanently seeded verified candidate: Vishwa M (RN-DL-2611-3AA1)")
    else:
        cursor.execute("""
            UPDATE applications
            SET license_pdf_path = ?, license_img_path = ?
            WHERE app_number = 'RN-DL-2611-3AA1'
        """, (license_pdf, license_img))
        conn.commit()

if __name__ == "__main__":
    init_db()
