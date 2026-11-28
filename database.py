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

    conn.commit()
    conn.close()
    print("Database initialized successfully at", DB_PATH)

if __name__ == "__main__":
    init_db()
