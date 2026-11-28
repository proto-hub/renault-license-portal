import openpyxl
from pathlib import Path
from config import MAPPING_FILE_PATH, DEFAULT_L3_EMAIL, DEFAULT_L4_EMAIL, DEFAULT_PRINTING_L1_EMAIL, DEFAULT_PRINTING_L2_EMAIL

def load_mapping():
    """
    Reads Mapping File.xlsx and returns a dict mapping user_email.lower() to GM and VP emails.
    """
    mapping = {}
    if not MAPPING_FILE_PATH.exists():
        return mapping

    try:
        wb = openpyxl.load_workbook(MAPPING_FILE_PATH, data_only=True)
        sheet = wb.active
        # Header is expected in row 1: User Mail, GM Mail, VP Mail
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            user_mail = str(row[0]).strip().lower()
            gm_mail = str(row[1]).strip() if len(row) > 1 and row[1] else ""
            vp_mail = str(row[2]).strip() if len(row) > 2 and row[2] else ""

            if user_mail and user_mail not in mapping:
                mapping[user_mail] = {
                    "gm_email": gm_mail,
                    "vp_email": vp_mail,
                    "l3_email": DEFAULT_L3_EMAIL,
                    "l4_email": DEFAULT_L4_EMAIL,
                    "printing_l1_email": DEFAULT_PRINTING_L1_EMAIL,
                    "printing_l2_email": DEFAULT_PRINTING_L2_EMAIL
                }
    except Exception as e:
        print(f"Error reading mapping file: {e}")

    return mapping

def lookup_mapping(user_email: str):
    """
    Look up GM, VP, L3, L4, Printing L1 & L2 for a given applicant email.
    """
    clean_email = user_email.strip().lower()
    mapping = load_mapping()
    if clean_email in mapping:
        return mapping[clean_email]
    
    # Return defaults if email not mapped
    return {
        "gm_email": "",
        "vp_email": "",
        "l3_email": DEFAULT_L3_EMAIL,
        "l4_email": DEFAULT_L4_EMAIL,
        "printing_l1_email": DEFAULT_PRINTING_L1_EMAIL,
        "printing_l2_email": DEFAULT_PRINTING_L2_EMAIL
    }

def get_all_mapped_users():
    mapping = load_mapping()
    return list(mapping.keys())

if __name__ == "__main__":
    print("Mapped users:", get_all_mapped_users())
    print("Lookup vishwa.mv2003@gmail.com:", lookup_mapping("vishwa.mv2003@gmail.com"))
