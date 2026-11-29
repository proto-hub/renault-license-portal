import os
import sqlite3
import datetime
from pathlib import Path
from config import DB_PATH, BASE_DIR, DATABASE_URL

# Handle potential Heroku/Render/Neon postgres prefix compatibility
CLEAN_DB_URL = DATABASE_URL
if CLEAN_DB_URL.startswith("postgres://"):
    CLEAN_DB_URL = CLEAN_DB_URL.replace("postgres://", "postgresql://", 1)

try:
    import psycopg2
    import psycopg2.extras
    PSYCOPG2_AVAILABLE = True
except ImportError:
    PSYCOPG2_AVAILABLE = False


class DictRow(dict):
    def __getitem__(self, item):
        if isinstance(item, int):
            return list(self.values())[item]
        return super().__getitem__(item)

    def get(self, item, default=None):
        if isinstance(item, int):
            vals = list(self.values())
            return vals[item] if 0 <= item < len(vals) else default
        return super().get(item, default)


class PostgresCursorWrapper:
    def __init__(self, raw_cursor, conn):
        self.cursor = raw_cursor
        self.conn = conn
        self._lastrowid = None

    def execute(self, query, params=None):
        # Convert SQLite ? placeholders to PostgreSQL %s placeholders
        clean_query = query.replace("?", "%s")
        is_insert = clean_query.strip().upper().startswith("INSERT INTO")
        if is_insert and "RETURNING" not in clean_query.upper():
            try:
                cq = clean_query.rstrip(" ;") + " RETURNING id"
                if params is not None:
                    self.cursor.execute(cq, params)
                else:
                    self.cursor.execute(cq)
                row = self.cursor.fetchone()
                if row and "id" in row:
                    self._lastrowid = row["id"]
                return self
            except Exception:
                # Table might not have 'id' column or another constraint
                self.conn.rollback()

        if params is not None:
            self.cursor.execute(clean_query, params)
        else:
            self.cursor.execute(clean_query)
        return self

    def fetchone(self):
        row = self.cursor.fetchone()
        return DictRow(row) if row is not None else None

    def fetchall(self):
        rows = self.cursor.fetchall()
        return [DictRow(r) for r in rows] if rows else []

    def fetchmany(self, size=None):
        rows = self.cursor.fetchmany(size) if size else self.cursor.fetchmany()
        return [DictRow(r) for r in rows] if rows else []

    @property
    def rowcount(self):
        return self.cursor.rowcount

    @property
    def lastrowid(self):
        return self._lastrowid

    def __iter__(self):
        return iter(self.cursor)


class PostgresConnectionWrapper:
    def __init__(self, conn):
        self.conn = conn

    def cursor(self):
        return PostgresCursorWrapper(self.conn.cursor(), self.conn)

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def is_postgres():
    return bool(CLEAN_DB_URL and PSYCOPG2_AVAILABLE)


def get_db():
    if is_postgres():
        try:
            raw_conn = psycopg2.connect(CLEAN_DB_URL, cursor_factory=psycopg2.extras.RealDictCursor)
            return PostgresConnectionWrapper(raw_conn)
        except Exception as e:
            print("PostgreSQL connection error, falling back to SQLite:", e)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    if is_postgres():
        # PostgreSQL Schema
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'APPROVER',
            full_name TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS otp_codes (
            id SERIAL PRIMARY KEY,
            email TEXT NOT NULL,
            code TEXT NOT NULL,
            purpose TEXT NOT NULL,
            used INTEGER DEFAULT 0,
            expires_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS lots (
            id SERIAL PRIMARY KEY,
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

        CREATE TABLE IF NOT EXISTS applications (
            id SERIAL PRIMARY KEY,
            app_number TEXT UNIQUE NOT NULL,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL,
            rn_number TEXT NOT NULL,
            blood_group TEXT NOT NULL,
            contact_number TEXT NOT NULL,
            state_dl_number TEXT NOT NULL,
            photo_filename TEXT NOT NULL,
            photo_base64 TEXT,
            gm_email TEXT NOT NULL,
            vp_email TEXT NOT NULL,
            l3_email TEXT NOT NULL,
            l4_email TEXT NOT NULL,
            printing_l1_email TEXT NOT NULL,
            printing_l2_email TEXT NOT NULL,
            status TEXT NOT NULL,
            current_stage TEXT NOT NULL,
            lot_id INTEGER REFERENCES lots(id),
            attempt_number INTEGER DEFAULT 1,
            test_result TEXT,
            license_number TEXT,
            license_pdf_path TEXT,
            license_img_path TEXT,
            rejection_reason TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS approval_tokens (
            token TEXT PRIMARY KEY,
            application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
            stage TEXT NOT NULL,
            action TEXT NOT NULL,
            used INTEGER DEFAULT 0,
            expires_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS action_logs (
            id SERIAL PRIMARY KEY,
            application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
            stage TEXT NOT NULL,
            action TEXT NOT NULL,
            actor_email TEXT,
            remarks TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS email_logs (
            id SERIAL PRIMARY KEY,
            recipient TEXT NOT NULL,
            subject TEXT NOT NULL,
            body_html TEXT NOT NULL,
            status TEXT NOT NULL,
            error_message TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        # Ensure schema migrations for existing tables
        try:
            cursor.execute("ALTER TABLE lots ADD COLUMN IF NOT EXISTS title TEXT;")
            cursor.execute("ALTER TABLE applications ADD COLUMN IF NOT EXISTS photo_base64 TEXT;")
        except Exception as mig_err:
            print("PostgreSQL migration note:", mig_err)

        conn.commit()
        conn.close()
        print("Neon PostgreSQL Database initialized successfully!")
    else:
        # SQLite Schema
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
            photo_base64 TEXT,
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
        print("SQLite Database initialized successfully at", DB_PATH)


if __name__ == "__main__":
    init_db()
