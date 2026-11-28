# Renault Group - Plant Testing Track Driving License Portal

A 100% open-source, zero-cost, centralized web application to automate and track the entire **Renault Group Testing Track Driving License** workflow.

---

## Key Features

1. **Auto-Mapping from Excel:**
   - Reads `Mapping File.xlsx` directly.
   - When an applicant inputs their email, the system automatically pulls their respective **GM Email** and **VP Email**.

2. **Multi-Level Approval Chain:**
   - **Level 1 (GM):** Approve / Reject (with single-click token links in email).
   - **Level 2 (VP):** Approve / Reject.
   - **Level 3 (L3 Safety Authority):** Approve / Reject.
   - **Level 4 (L4 Plant Operations):** Approve / Reject.
   - Real-time notification emails sent to candidate at every single stage.

3. **Track Testing & Invigilator Portal:**
   - Create and announce **LOT batches** (Date, Time, Track Venue).
   - Test Evaluation:
     - **PASS:** Automatically forwards to Printing L1 Approver.
     - **FAIL:** Sends test failure notification.
     - **ABSENT:** Automatically marks absent, reschedules candidate to the next LOT queue (e.g. LOT 2), and notifies candidate.

4. **Post-Test Printing Sign-Offs (L1 ➔ L2):**
   - **Printing L1 Approver:** Approves -> Notifies applicant (*"L1 Approved! Waiting for L2 Review"*).
   - **Printing L2 Approver:** Final sign-off -> Generates Driving License Card and PDF Certificate.

5. **Automated Digital License Generation:**
   - Uses Pillow & ReportLab to dynamically render official Renault Plant Driving License (PNG & PDF).
   - Embeds candidate photo, name, RN number, blood group, validity, and scannable verification QR code.
   - Automatically attaches the license to the final approval email.

6. **Email Outbox Inspector:**
   - Live web interface to inspect every triggered HTML email and preview action buttons in real time.

---

## Quick Start (How to Run)

### 1. Launch the Application
Double-click `start.bat` or run:
```bash
python app.py
```
Open your browser to: **`http://localhost:5000`**

### 2. Configure Email (Gmail or Outlook)
By default, the application runs in **Safe Mock Mode** (emails are recorded and viewable in the **Outbox Inspector** at `http://localhost:5000/admin/outbox`).

To enable real email dispatch:
1. Copy `.env.example` to `.env` or edit `config.py`.
2. For **Gmail**:
   - Set `EMAIL_PROVIDER = "gmail"`
   - Set `GMAIL_USER = "your_email@gmail.com"`
   - Set `GMAIL_APP_PASSWORD = "your_16_digit_app_password"`
3. To switch to **Outlook / Office 365**:
   - Set `EMAIL_PROVIDER = "outlook"`
   - Set `OUTLOOK_USER = "your_email@renault.com"`
   - Set `OUTLOOK_PASSWORD = "your_password"`

---

## Portal URLs

| Portal | URL | Description |
| :--- | :--- | :--- |
| **Applicant Form** | `http://localhost:5000/apply` | New application submission |
| **Live Tracker** | `http://localhost:5000/track` | Step-by-step progress timeline |
| **Approver Portal** | `http://localhost:5000/approver` | GM, VP, L3, and L4 approvals |
| **Invigilator** | `http://localhost:5000/invigilator` | LOT scheduling & evaluation |
| **Printing Approvals** | `http://localhost:5000/printing` | L1 & L2 sign-offs |
| **Central Admin** | `http://localhost:5000/admin` | Master dashboard |
| **Email Outbox** | `http://localhost:5000/admin/outbox` | Live email previewer |
| **Role Switcher** | `http://localhost:5000/login` | Quick role navigator |
