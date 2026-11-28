import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "static" / "uploads"
LICENSE_DIR = BASE_DIR / "static" / "licenses"
IMG_DIR = BASE_DIR / "static" / "img"
DB_PATH = BASE_DIR / "renault_license.db"
MAPPING_FILE_PATH = BASE_DIR / "Mapping File.xlsx"

EMBLEM_WHITE_PATH = IMG_DIR / "renault_emblem_white.png"
EMBLEM_BLACK_PATH = IMG_DIR / "renault_emblem_black.png"

# Ensure directories exist
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
LICENSE_DIR.mkdir(parents=True, exist_ok=True)
IMG_DIR.mkdir(parents=True, exist_ok=True)

# Application Settings
SECRET_KEY = os.getenv("SECRET_KEY", "renault-plant-track-license-secret-2026")
PORT = int(os.getenv("PORT", 5000))
HOST = os.getenv("HOST", "0.0.0.0")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

# App Base URL for one-click email links
APP_BASE_URL = os.getenv("APP_BASE_URL", f"http://localhost:{PORT}")

# Default L3, L4, Invigilator, Printing Approver emails
DEFAULT_L3_EMAIL = os.getenv("DEFAULT_L3_EMAIL", "vishwamurugan24@gmail.com")
DEFAULT_L4_EMAIL = os.getenv("DEFAULT_L4_EMAIL", "vijaykrish0071@gmail.com")
DEFAULT_INVIGILATOR_EMAIL = os.getenv("DEFAULT_INVIGILATOR_EMAIL", "vishwamurugan24@gmail.com")
DEFAULT_PRINTING_L1_EMAIL = os.getenv("DEFAULT_PRINTING_L1_EMAIL", "vishwamurugan24@gmail.com")
DEFAULT_PRINTING_L2_EMAIL = os.getenv("DEFAULT_PRINTING_L2_EMAIL", "vijaykrish0071@gmail.com")

# Email Provider Configuration: 'gmail' or 'outlook'
EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "gmail")  # 'gmail' or 'outlook'

# Gmail SMTP settings
GMAIL_SMTP_SERVER = "smtp.gmail.com"
GMAIL_SMTP_PORT = 587
GMAIL_USER = "vijaykrish0071@gmail.com"
GMAIL_APP_PASSWORD = "oasc nmwt rish jixt"

# Outlook / Office365 SMTP settings
OUTLOOK_SMTP_SERVER = "smtp.office365.com"
OUTLOOK_SMTP_PORT = 587
OUTLOOK_USER = os.getenv("OUTLOOK_USER", "")
OUTLOOK_PASSWORD = os.getenv("OUTLOOK_PASSWORD", "")

# Mock Mode: when credentials are empty, emails are logged to the in-app Outbox viewer
ENABLE_EMAIL_MOCK_FALLBACK = True
