import os
import datetime
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as RLImage, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.graphics.shapes import Drawing, Rect, String, Group
from reportlab.graphics.barcode import qr
from reportlab.pdfgen import canvas

from config import LICENSE_DIR, UPLOAD_DIR, APP_BASE_URL, EMBLEM_WHITE_PATH, EMBLEM_BLACK_PATH

def generate_qr_image(data_text: str, target_size: int = 140) -> Image.Image:
    """
    Generates a high-quality QR code PIL image using reportlab's pure python QR engine.
    """
    w = qr.QrCodeWidget(data_text)
    w.qr.make()
    module_count = w.qr.getModuleCount()
    if module_count == 0:
        return Image.new("RGBA", (target_size, target_size), (255, 255, 255, 255))
    
    scale = max(2, target_size // module_count)
    img_size = module_count * scale
    qr_img = Image.new("RGBA", (img_size, img_size), (255, 255, 255, 255))
    draw = ImageDraw.Draw(qr_img)

    for r in range(module_count):
        for c in range(module_count):
            if w.qr.isDark(r, c):
                draw.rectangle([c * scale, r * scale, (c + 1) * scale - 1, (r + 1) * scale - 1], fill=(26, 26, 26, 255))
    
    if img_size != target_size:
        qr_img = qr_img.resize((target_size, target_size), Image.Resampling.NEAREST)
    return qr_img

def generate_license_image(app_data: dict) -> str:
    """
    Generates a high-resolution PNG Driving License Card.
    """
    width, height = 900, 540 # 16:9 standard card aspect ratio
    card = Image.new("RGBA", (width, height), (255, 255, 255, 255))
    draw = ImageDraw.Draw(card)

    # 1. Colors - Pure White Edition
    renault_yellow = (255, 204, 0, 255)   # #FFCC00
    brand_black = (0, 0, 0, 255)           # #000000
    text_gray = (55, 65, 81, 255)
    border_gray = (229, 231, 235, 255)
    pure_white = (255, 255, 255, 255)
    accent_green = (16, 185, 129, 255)

    # Background (Pure White)
    draw.rectangle([0, 0, width, height], fill=pure_white)

    # Top Header Bar (White with Yellow Border)
    draw.rectangle([0, 0, width, 95], fill=pure_white)
    # Yellow Accent Stripe
    draw.rectangle([0, 95, width, 102], fill=renault_yellow)

    # Bottom Footer Bar (White with Yellow Border)
    draw.rectangle([0, height - 36, width, height], fill=pure_white)
    draw.rectangle([0, height - 40, width, height - 36], fill=renault_yellow)

    # Card Border
    draw.rectangle([0, 0, width-1, height-1], outline=(200, 200, 200, 255), width=2)

    # Load Fonts
    try:
        font_title = ImageFont.truetype("arialbd.ttf", 26)
        font_sub = ImageFont.truetype("arial.ttf", 14)
        font_label = ImageFont.truetype("arialbd.ttf", 13)
        font_val = ImageFont.truetype("arialbd.ttf", 16)
        font_badge = ImageFont.truetype("arialbd.ttf", 13)
        font_footer = ImageFont.truetype("arial.ttf", 12)
    except Exception:
        font_title = ImageFont.load_default()
        font_sub = ImageFont.load_default()
        font_label = ImageFont.load_default()
        font_val = ImageFont.load_default()
        font_badge = ImageFont.load_default()
        font_footer = ImageFont.load_default()

    # Draw Official Renault Black Emblem in Header
    emblem_placed = False
    if EMBLEM_BLACK_PATH.exists():
        try:
            emblem = Image.open(EMBLEM_BLACK_PATH).convert("RGBA")
            e_h = 68
            e_w = int(e_h * (emblem.width / emblem.height))
            emblem_resized = emblem.resize((e_w, e_h), Image.Resampling.LANCZOS)
            card.paste(emblem_resized, (32, 14), emblem_resized)
            emblem_placed = True
        except Exception as e:
            print(f"Error loading emblem: {e}")

    if not emblem_placed:
        draw.polygon([(40, 48), (55, 22), (70, 48), (55, 74)], fill=renault_yellow)
        draw.polygon([(46, 48), (55, 32), (64, 48), (55, 64)], fill=brand_black)

    draw.text((95, 22), "RENAULT GROUP", fill=brand_black, font=font_title)
    draw.text((95, 56), "PLANT TESTING TRACK - AUTHORIZED DRIVING LICENSE", fill=text_gray, font=font_sub)

    # License Status Badge
    draw.rounded_rectangle([width - 190, 28, width - 30, 68], radius=6, fill=accent_green)
    draw.text((width - 175, 38), "TRACK CERTIFIED", fill=(255, 255, 255, 255), font=font_badge)

    # Photo Placement (Left)
    photo_box = [35, 125, 205, 345]
    draw.rectangle(photo_box, fill=(245, 245, 245, 255), outline=brand_black, width=2)
    
    photo_filename = app_data.get("photo_filename")
    photo_placed = False
    if photo_filename:
        photo_path = UPLOAD_DIR / photo_filename
        if photo_path.exists():
            try:
                user_photo = Image.open(photo_path).convert("RGBA")
                user_photo = user_photo.resize((166, 216), Image.Resampling.LANCZOS)
                card.paste(user_photo, (37, 127))
                photo_placed = True
            except Exception as e:
                print(f"Error loading photo: {e}")

    if not photo_placed:
        draw.text((70, 220), "[ PHOTO ]", fill=(120, 120, 120, 255), font=font_val)

    # Details Section (Middle)
    x_lbl = 230
    x_val = 370
    y_start = 125
    row_gap = 35

    fields = [
        ("LICENSE NO:", app_data.get("license_number", f"RN-TRK-{app_data.get('id', '0000'):04d}")),
        ("FULL NAME:", app_data.get("full_name", "-")),
        ("RN NUMBER:", app_data.get("rn_number", "-")),
        ("BLOOD GROUP:", app_data.get("blood_group", "-")),
        ("STATE DL NO:", app_data.get("state_dl_number", "-")),
        ("ISSUE DATE:", datetime.datetime.now().strftime("%d-%b-%Y")),
        ("VALID TILL:", (datetime.datetime.now() + datetime.timedelta(days=730)).strftime("%d-%b-%Y")),
        ("AUTH TRACK:", "ZONE A/B - PROVING GROUNDS"),
    ]

    for i, (label, val) in enumerate(fields):
        y = y_start + (i * row_gap)
        draw.text((x_lbl, y), label, fill=(90, 95, 105, 255), font=font_label)
        if label == "BLOOD GROUP:":
            # Blood Group Pill
            draw.rounded_rectangle([x_val - 4, y - 2, x_val + 70, y + 22], radius=4, fill=(239, 68, 68, 255))
            draw.text((x_val + 8, y), str(val), fill=(255, 255, 255, 255), font=font_val)
        elif label == "LICENSE NO:":
            draw.text((x_val, y), str(val), fill=(180, 83, 9, 255), font=font_val)
        else:
            draw.text((x_val, y), str(val), fill=(17, 24, 39, 255), font=font_val)

    # QR Code (Right side)
    qr_data = f"RENAULT PLANT DRIVING LICENSE\nNo: {app_data.get('license_number')}\nName: {app_data.get('full_name')}\nRN: {app_data.get('rn_number')}\nValid: 2 Years\nVerification: {APP_BASE_URL}/track?app_number={app_data.get('app_number')}"
    try:
        qr_img = generate_qr_image(qr_data, target_size=140)
        card.paste(qr_img, (width - 180, 130), qr_img)
        draw.text((width - 170, 285), "SCAN TO VERIFY", fill=(100, 100, 100, 255), font=font_badge)
    except Exception as e:
        print(f"Error generating QR code: {e}")

    # Official Safety Stamp
    stamp_box = [width - 200, 340, width - 30, 435]
    draw.rounded_rectangle(stamp_box, radius=8, outline=renault_yellow, width=2)
    draw.text((width - 190, 350), "RENAULT GROUP", fill=brand_black, font=font_badge)
    draw.text((width - 190, 375), "SAFETY APPROVED", fill=accent_green, font=font_val)
    draw.text((width - 190, 405), "TRACK AUTHORIZED", fill=(100, 100, 100, 255), font=font_sub)

    # Footer
    footer_text = "Property of Renault Group. Valid only for authorized plant test tracks and proving grounds."
    draw.text((40, height - 28), footer_text, fill=(200, 200, 200, 255), font=font_footer)

    # Output file
    output_filename = f"license_{app_data.get('app_number', 'temp')}.png"
    output_path = LICENSE_DIR / output_filename
    card.save(output_path, "PNG", dpi=(300, 300))
    return str(output_path)

def generate_license_pdf(app_data: dict, license_img_path: str) -> str:
    """
    Generates a printable PDF enclosing the generated Renault driving license card and official certificate terms.
    """
    output_filename = f"license_{app_data.get('app_number', 'temp')}.pdf"
    output_path = LICENSE_DIR / output_filename

    c = canvas.Canvas(str(output_path), pagesize=letter)
    page_w, page_h = letter

    # Title & Banner (Clean White Edition)
    c.setFillColor(colors.white)
    c.rect(0, page_h - 75, page_w, 75, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#FFCC00"))
    c.rect(0, page_h - 78, page_w, 3, fill=1, stroke=0)

    # Official Renault Black Emblem in PDF Header
    if EMBLEM_BLACK_PATH.exists():
        try:
            c.drawImage(str(EMBLEM_BLACK_PATH), 35, page_h - 68, width=38, height=50, mask='auto')
        except Exception as e:
            print(f"Error drawing PDF emblem: {e}")

    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(85, page_h - 45, "RENAULT GROUP")
    c.setFillColor(colors.HexColor("#374151"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(250, page_h - 45, "| PLANT TESTING TRACK AUTHORIZED DRIVER CERTIFICATE")

    # Draw the License Card Image centered
    card_w = 480
    card_h = 288
    card_x = (page_w - card_w) / 2
    card_y = page_h - 390
    c.drawImage(license_img_path, card_x, card_y, width=card_w, height=card_h)

    # Terms and Authorization Section
    c.setFillColor(colors.HexColor("#1A1A1A"))
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, page_h - 430, "Terms of Plant Driving Authorization:")

    terms = [
        "1. This license authorizes the holder to operate certified test vehicles on Renault plant tracks and proving grounds.",
        "2. The holder must adhere to track speed limits, flag signals, and safety protocols at all times.",
        "3. Standard PPE including safety shoes, high-visibility vest, and safety helmet must be worn where mandated.",
        "4. This authorization is subject to periodic review and renewal every 2 years.",
        "5. Revocable immediately in the event of safety protocol non-compliance or unauthorized track entry."
    ]

    c.setFont("Helvetica", 10)
    c.setFillColor(colors.HexColor("#374151"))
    y_text = page_h - 455
    for term in terms:
        c.drawString(50, y_text, term)
        y_text -= 18

    # Signatures
    c.setStrokeColor(colors.HexColor("#9CA3AF"))
    c.setLineWidth(1)
    
    # Sig 1: Invigilator
    c.line(50, page_h - 600, 220, page_h - 600)
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(colors.HexColor("#111827"))
    c.drawString(50, page_h - 615, "Track Invigilator Signature")
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.HexColor("#6B7280"))
    c.drawString(50, page_h - 628, "Renault Testing Grounds")

    # Sig 2: Printing & Safety Authority
    c.line(380, page_h - 600, 550, page_h - 600)
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(colors.HexColor("#111827"))
    c.drawString(380, page_h - 615, "Plant Safety Officer (L2)")
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.HexColor("#6B7280"))
    c.drawString(380, page_h - 628, "Renault Group Operations")

    # Footer
    c.setFillColor(colors.HexColor("#9CA3AF"))
    c.setFont("Helvetica", 8)
    c.drawString(50, 30, f"Generated automatically on {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - Verification: {APP_BASE_URL}/track?app_number={app_data.get('app_number')}")

    c.save()
    return str(output_path)

def generate_license_bundle(app_data: dict):
    """
    Generates both PNG card and PDF certificate, and returns paths.
    """
    img_path = generate_license_image(app_data)
    pdf_path = generate_license_pdf(app_data, img_path)
    return img_path, pdf_path

if __name__ == "__main__":
    test_data = {
        "id": 1,
        "app_number": "RN-DL-2026-0001",
        "license_number": "RN-TRK-2026-0001",
        "full_name": "Vishwa Murugan",
        "rn_number": "RN984210",
        "blood_group": "O+ve",
        "state_dl_number": "TN-07-202100892",
        "photo_filename": ""
    }
    img, pdf = generate_license_bundle(test_data)
    print("Generated Image:", img)
    print("Generated PDF:", pdf)
