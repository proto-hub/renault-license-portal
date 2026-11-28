import sys
import os
import shutil
from pathlib import Path
from PIL import Image

# Ensure test photo exists
test_photo_dir = Path("static/uploads")
test_photo_dir.mkdir(parents=True, exist_ok=True)
dummy_photo_path = test_photo_dir / "test_driver.jpg"
if not dummy_photo_path.exists():
    img = Image.new("RGB", (200, 250), color=(50, 100, 150))
    img.save(dummy_photo_path, "JPEG")

from app import app, get_application_by_id, process_stage_transition, create_lot, evaluate_test
from database import init_db, get_db

def run_e2e_test():
    print("=" * 60)
    print("RUNNING END-TO-END RENAULT TRACK LICENSE TEST SUITE")
    print("=" * 60)

    init_db()

    with app.test_client() as client:
        # 1. Test Excel Mapping API lookup
        print("\n[Step 1] Testing Excel Mapping API for 'vishwa.mv2003@gmail.com'...")
        res = client.get("/api/lookup-user?email=vishwa.mv2003@gmail.com")
        assert res.status_code == 200, "Mapping lookup failed"
        mapping = res.get_json()
        print(f"  -> Found GM: {mapping['gm_email']} | VP: {mapping['vp_email']}")
        assert mapping['gm_email'] == "vishwamurugan24@gmail.com"
        assert mapping['vp_email'] == "vijaykrish0071@gmail.com"

        # 2. Submit new application
        print("\n[Step 2] Submitting new candidate application...")
        with open(dummy_photo_path, "rb") as photo_file:
            data = {
                "full_name": "Vishwa Murugan",
                "email": "vishwa.mv2003@gmail.com",
                "rn_number": "RN782910",
                "blood_group": "O+ve",
                "contact_number": "+91 9840123456",
                "state_dl_number": "TN-09-20220019283",
                "photo": (photo_file, "driver.jpg")
            }
            res = client.post("/apply", data=data, content_type="multipart/form-data", follow_redirects=True)
            assert res.status_code == 200

        # Retrieve inserted app
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM applications WHERE email = 'vishwa.mv2003@gmail.com' ORDER BY id DESC LIMIT 1")
        row = cursor.fetchone()
        conn.close()
        assert row is not None, "Application not saved in DB"
        app_id = row["id"]
        app_num = row["app_number"]
        print(f"  -> Created Application: {app_num} (ID: {app_id}) with Status: {row['status']}")
        assert row["status"] == "PENDING_GM"
        assert row["gm_email"] == "vishwamurugan24@gmail.com"
        assert row["vp_email"] == "vijaykrish0071@gmail.com"

        # 3. GM Approves
        print("\n[Step 3] GM Approves request...")
        msg = process_stage_transition(app_id, "GM", "APPROVE", actor_email="vishwamurugan24@gmail.com")
        print(f"  -> {msg}")
        app_rec = get_application_by_id(app_id)
        assert app_rec["status"] == "PENDING_VP"

        # 4. VP Approves
        print("\n[Step 4] VP Approves request...")
        msg = process_stage_transition(app_id, "VP", "APPROVE", actor_email="vijaykrish0071@gmail.com")
        print(f"  -> {msg}")
        app_rec = get_application_by_id(app_id)
        assert app_rec["status"] == "PENDING_L3"

        # 5. L3 Approves
        print("\n[Step 5] L3 Approver approves request...")
        msg = process_stage_transition(app_id, "L3", "APPROVE", actor_email="track.safety.l3@renault.com")
        print(f"  -> {msg}")
        app_rec = get_application_by_id(app_id)
        assert app_rec["status"] == "PENDING_L4"

        # 6. L4 Approves
        print("\n[Step 6] L4 Approver approves request...")
        msg = process_stage_transition(app_id, "L4", "APPROVE", actor_email="plant.operations.l4@renault.com")
        print(f"  -> {msg}")
        app_rec = get_application_by_id(app_id)
        assert app_rec["status"] == "ALL_APPROVED_AWAITING_LOT"

        # 7. Invigilator creates LOT-01 & assigns candidate
        print("\n[Step 7] Invigilator creates LOT-01 & assigns slot...")
        res = client.post("/invigilator/create-lot", data={
            "lot_code": "LOT-01",
            "title": "Speed & Dynamics Test Track Batch",
            "test_date": "2026-12-05",
            "test_time": "10:30",
            "venue": "Renault Track Sector 2, Zone B",
            "notes": "Helmet mandatory"
        }, follow_redirects=True)
        assert res.status_code == 200

        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM lots WHERE lot_code = 'LOT-01'")
        lot_id = cursor.fetchone()["id"]
        conn.close()

        res = client.post("/invigilator/assign-lot", data={
            "application_id": app_id,
            "lot_id": lot_id
        }, follow_redirects=True)
        assert res.status_code == 200
        app_rec = get_application_by_id(app_id)
        assert app_rec["status"] == "LOT_ASSIGNED"
        print(f"  -> Assigned to LOT-01. Status: {app_rec['status']}")

        # 8. Test ABSENT condition: Candidate is marked absent and auto-rescheduled!
        print("\n[Step 8] Testing ABSENT condition on track evaluation day...")
        res = client.post("/invigilator/evaluate", data={
            "application_id": app_id,
            "result": "ABSENT",
            "remarks": "Candidate did not report on time"
        }, follow_redirects=True)
        assert res.status_code == 200
        app_rec = get_application_by_id(app_id)
        print(f"  -> Status after Absent: {app_rec['status']} (Current stage: {app_rec['current_stage']}, Attempt: {app_rec['attempt_number']})")
        assert app_rec["status"] == "TEST_ABSENT"
        assert app_rec["current_stage"] == "REASSIGNED_NEXT_LOT"
        assert app_rec["attempt_number"] == 2

        # 9. Invigilator re-schedules candidate to LOT-02 and candidate PASSES
        print("\n[Step 9] Invigilator assigns candidate to LOT-02 & evaluates PASS...")
        client.post("/invigilator/create-lot", data={
            "lot_code": "LOT-02",
            "title": "Proving Grounds Retest Batch",
            "test_date": "2026-12-12",
            "test_time": "14:00",
            "venue": "Renault Main Track Zone A"
        })
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM lots WHERE lot_code = 'LOT-02'")
        lot2_id = cursor.fetchone()["id"]
        conn.close()

        client.post("/invigilator/assign-lot", data={"application_id": app_id, "lot_id": lot2_id})
        
        # Now mark PASS
        res = client.post("/invigilator/evaluate", data={
            "application_id": app_id,
            "result": "PASS",
            "remarks": "Excellent vehicle control and adherence to speed limit"
        }, follow_redirects=True)
        assert res.status_code == 200
        app_rec = get_application_by_id(app_id)
        print(f"  -> Candidate PASSED! Status: {app_rec['status']} (Next: Printing L1)")
        assert app_rec["status"] == "PENDING_PRINTING_L1"

        # 10. Printing L1 Approves
        print("\n[Step 10] Printing L1 Approver authorizes printing...")
        msg = process_stage_transition(app_id, "PRINTING_L1", "APPROVE", actor_email="license.print.l1@renault.com")
        print(f"  -> {msg}")
        app_rec = get_application_by_id(app_id)
        assert app_rec["status"] == "PENDING_PRINTING_L2"

        # 11. Printing L2 Approves & Generates License!
        print("\n[Step 11] Printing L2 Approver gives final sign-off & triggers license generation...")
        msg = process_stage_transition(app_id, "PRINTING_L2", "APPROVE", actor_email="license.print.l2@renault.com")
        print(f"  -> {msg}")
        app_rec = get_application_by_id(app_id)
        assert app_rec["status"] == "LICENSE_GENERATED"
        print(f"  -> Issued License No: {app_rec['license_number']}")
        print(f"  -> Badge Image: {app_rec['license_img_path']}")
        print(f"  -> PDF Certificate: {app_rec['license_pdf_path']}")
        assert Path(app_rec['license_img_path']).exists(), "License image was not created"
        assert Path(app_rec['license_pdf_path']).exists(), "License PDF was not created"

        # 12. Check Email Logs (Outbox)
        print("\n[Step 12] Verifying Email Outbox Audit Trail...")
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM email_logs")
        email_count = cursor.fetchone()[0]
        cursor.execute("SELECT recipient, subject, status FROM email_logs ORDER BY id DESC LIMIT 5")
        recent_emails = cursor.fetchall()
        conn.close()
        print(f"  -> Total emails triggered throughout workflow: {email_count}")
        for em in recent_emails:
            print(f"     * To: {em['recipient']} | Subject: {em['subject'][:45]}... | Status: {em['status']}")
        assert email_count >= 10, "Expected at least 10 lifecycle notification emails"

    print("\n" + "=" * 60)
    print("ALL 12 END-TO-END WORKFLOW TESTS PASSED PERFECTLY!")
    print("=" * 60)

if __name__ == "__main__":
    run_e2e_test()
