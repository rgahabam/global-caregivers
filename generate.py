#!/usr/bin/env python3
"""Build the document set for each applicant in applicants.json.

Install locally: pip install fpdf2 pillow
Add an applicant locally:
  python generate.py --add "Rosa Lim" --city Bacolod --age 29 --dob "08 June 1997"
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
from datetime import date, timedelta
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image, ImageDraw

OUT_DIR = Path("output")
ASSET_DIR = Path("assets")
DATA = Path("applicants.json")
LOGO = ASSET_DIR / "logo.png"
SIG = ASSET_DIR / "signature.png"
FLAG = ASSET_DIR / "flag.png"

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
FONT_PATH = next((p for p in FONT_CANDIDATES if Path(p).exists()), None)
FAMILY = "DocFont" if FONT_PATH else "Helvetica"

AGENCY = "Global Caregivers Inc."
EMPLOYER = "Northern Pines Care Home Inc."
LICENSE = "DMW-124-LB-0724"
ADDRESS = "Suite 205, Legaspi Tower, 1000 Roxas Blvd., Manila"
TEL = "(02) 8123-4567"

FEE_LOCAL = 12500
FEE_CAD = 400
NAVY = (18, 44, 82, 255)
INK = (24, 30, 48, 255)
RED = (216, 10, 26, 255)

LEAF = [
    (0.500, 0.000), (0.440, 0.180), (0.320, 0.110), (0.355, 0.290),
    (0.180, 0.230), (0.255, 0.370), (0.030, 0.400), (0.215, 0.560),
    (0.170, 0.660), (0.450, 0.640), (0.430, 0.900), (0.500, 0.860),
    (0.570, 0.900), (0.550, 0.640), (0.830, 0.660), (0.785, 0.560),
    (0.970, 0.400), (0.745, 0.370), (0.820, 0.230), (0.645, 0.290),
    (0.680, 0.110), (0.560, 0.180),
]


def _leaf(draw: ImageDraw.ImageDraw, cx: float, cy: float, h: float, fill) -> None:
    draw.polygon([(cx + (x - 0.5) * h, cy + (y - 0.5) * h) for x, y in LEAF], fill=fill)


def make_logo(path: Path) -> None:
    s = 320
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 14
    shield = [
        (m + 0.16 * s, m + 0.10 * s), (s - m - 0.16 * s, m + 0.10 * s),
        (s - m - 0.10 * s, m + 0.62 * s), (s / 2, m + 0.94 * s),
        (m + 0.10 * s, m + 0.62 * s),
    ]
    d.line(shield + [shield[0]], fill=NAVY, width=9, joint="curve")
    _leaf(d, s / 2, s * 0.46, s * 0.44, NAVY)
    img.save(path)


def make_flag(path: Path) -> None:
    w, h = 300, 200
    img = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w // 4, h), fill=RED)
    d.rectangle((w - w // 4, 0, w, h), fill=RED)
    _leaf(d, w / 2, h * 0.52, h * 0.80, RED)
    img.save(path)


def make_signature(path: Path, seed: int = 7) -> None:
    rng = random.Random(seed)
    w, h = 460, 150
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def stroke(width: int, amp: float, phase: float, jitter: float) -> None:
        pts = []
        for i in range(90):
            t = i / 89
            pts.append((
                30 + (w - 60) * t,
                (h / 2 - 8) + amp * math.sin(t * 8.2 + phase) + rng.uniform(-jitter, jitter),
            ))
        d.line(pts, fill=INK, width=width, joint="curve")

    stroke(5, 20, 0.0, 0.9)
    stroke(3, 26, 2.1, 1.6)
    stroke(2, 14, 4.4, 2.2)
    d.line([(46, h - 34), (w - 52, h - 42)], fill=INK, width=2, joint="curve")
    img.save(path)


def ensure_assets() -> None:
    ASSET_DIR.mkdir(exist_ok=True)
    if not LOGO.exists():
        make_logo(LOGO)
    if not FLAG.exists():
        make_flag(FLAG)
    if not SIG.exists():
        make_signature(SIG)


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")


def passport_no(rng: random.Random) -> str:
    return "P" + "".join(rng.choice("0123456789") for _ in range(7)) + rng.choice(
        "ABCDEFGHJKLMNPQRSTUVWXYZ"
    )


class Doc(FPDF):
    ref = ""

    def __init__(self, title: str = "Official Document"):
        super().__init__(format="A4")
        self.set_margins(20, 20, 20)
        self.set_auto_page_break(True, 24)
        self.set_title(title)
        self.set_author(AGENCY)
        self.set_creator(AGENCY)
        self.set_producer("Adobe PDF Library 17.0")
        if FONT_PATH:
            self.add_font(FAMILY, "", FONT_PATH)
            self.add_font(FAMILY, "B", FONT_PATH)
        self.set_font(FAMILY, "", 11)

    def header(self):
        self.image(str(LOGO), x=self.l_margin, y=11, w=13)
        self.image(str(FLAG), x=self.w - self.r_margin - 19, y=12, w=19)
        self.set_font(FAMILY, "B", 10)
        self.cell(0, 8, AGENCY.upper(), align="C",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FAMILY, "", 7.5)
        self.cell(0, 4, f"{LICENSE}  |  {ADDRESS}  |  {TEL}",
                  align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(120, 120, 120)
        self.line(self.l_margin, self.get_y() + 2, self.w - self.r_margin, self.get_y() + 2)
        self.ln(9)
        self.set_font(FAMILY, "", 11)

    def footer(self):
        self.set_y(-16)
        self.set_font(FAMILY, "", 7.5)
        self.set_text_color(110, 110, 110)
        self.cell(0, 5, f"System-generated document. Ref {self.ref}", align="C")
        self.set_text_color(0, 0, 0)

    def h1(self, text: str, size: float = 15):
        self.set_font(FAMILY, "B", size)
        self.cell(0, 10, text, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(4)

    def sub(self, text: str):
        self.set_font(FAMILY, "", 8.5)
        self.cell(0, 4, text, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(4)

    def kv(self, label: str, value: str):
        self.set_font(FAMILY, "B", 10)
        self.cell(42, 6, label)
        self.set_font(FAMILY, "", 10)
        self.multi_cell(0, 6, value, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def para(self, text: str, size: float = 10.5):
        self.set_font(FAMILY, "", size)
        self.multi_cell(0, 5.5, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def sign_block(self, name: str, title: str):
        self.ln(16)
        y = self.get_y()
        self.image(str(SIG), x=self.l_margin + 1, y=y - 15, w=42)
        self.set_draw_color(60, 60, 60)
        self.line(self.l_margin, y, self.l_margin + 60, y)
        self.ln(2)
        self.set_font(FAMILY, "B", 10)
        self.cell(0, 5, name, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FAMILY, "", 9)
        self.cell(0, 5, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def out_dir(v: dict) -> Path:
    d = OUT_DIR / v["slug"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_job_offer(v: dict, rng: random.Random) -> Path:
    d = out_dir(v)
    pdf = Doc("Job Offer Letter")
    pdf.ref = v["app_ref"]
    pdf.add_page()
    pdf.h1("JOB OFFER LETTER")

    today = date.today()
    pdf.kv("DATE", today.strftime("%d %B %Y"))
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT NO.", v["passport"])
    pdf.kv("ADDRESS", f"{v['city']}, Philippines")
    pdf.ln(4)

    pdf.para(f"Dear {v['name']},")
    pdf.ln(1)
    pdf.para(
        f"We are pleased to offer you the position of CAREGIVER with {EMPLOYER}, "
        "Edmonton, Alberta, following your successful interview."
    )

    pdf.ln(3)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "EMPLOYMENT DETAILS", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.kv("Position", "Caregiver (NOC 44101, TEER 4)")
    pdf.kv("Employer", EMPLOYER)
    pdf.kv("LMIA No.", v["lmia"])
    pdf.kv("Location", "Edmonton, Alberta, Canada")
    pdf.kv("Salary", "CAD $25.00 per hour, 40 hours per week")
    pdf.kv("Contract", "24 months, renewable")
    pdf.kv("Start date", (today + timedelta(days=60)).strftime("%d %B %Y"))
    pdf.kv("Accommodation", "Provided by employer, shared, utilities included")

    pdf.ln(3)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "CONDITIONS", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        "1. Approval of a Canadian work permit by IRCC.\n"
        "2. Payment of the processing and placement fee per the schedule below.\n"
        "3. Medical clearance from an IRCC panel physician.\n"
        "4. Signed contract returned within 15 days of this letter."
    )

    pdf.ln(2)
    pdf.para(
        f"PLACEMENT FEE: CAD ${FEE_CAD}, payable to {AGENCY}, representing IRCC "
        "work permit fees (CAD $155), open permit holder fee (CAD $100), biometrics "
        "(CAD $85) and handling cost (CAD $60). Refundable in full if the work "
        "permit is refused."
    )

    pdf.sign_block("Maria Reyes", "HR Coordinator")
    path = d / "1_job_offer.pdf"
    pdf.output(path)
    return path


def create_receipt(v: dict, rng: random.Random) -> Path:
    d = out_dir(v)
    pdf = Doc("Payment Receipt")
    pdf.ref = f"OR-{rng.randint(100000, 999999)}"
    pdf.add_page()
    pdf.h1("ACKNOWLEDGEMENT RECEIPT", 14)
    pdf.sub("Issued for the processing fee on the offer referenced below")

    pdf.kv("DATE", date.today().strftime("%d %B %Y"))
    pdf.kv("RECEIVED FROM", v["name"])
    pdf.kv("APPLICATION REF.", v["app_ref"])
    pdf.kv("PARTICULARS", "Processing and document handling fee, caregiver placement")
    pdf.kv("AMOUNT", f"PHP {FEE_LOCAL:,.2f}")
    pdf.kv("MODE", "GCash")
    pdf.ln(3)

    pdf.para(
        "Received the amount stated above. Balance remaining on the placement fee "
        f"is PHP 17,800 (CAD ${FEE_CAD} settlement-funds verification), payable "
        "before permit issuance."
    )
    pdf.ln(2)
    pdf.para(
        "The processing fee is refundable in full if the work permit is refused by IRCC. "
        "Keep this receipt; it is required with your passport submission."
    )

    pdf.sign_block("Maria Reyes", "HR Coordinator")
    path = d / "2_receipt.pdf"
    pdf.output(path)
    return path


def create_preapproval(v: dict, rng: random.Random) -> Path:
    d = out_dir(v)
    pdf = Doc("IRCC Pre-Approval")
    pdf.ref = v["file_no"]
    pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA", 13)
    pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("PRE-APPROVAL - ELIGIBILITY CONFIRMED (NOT A PERMIT)", 11.5)

    pdf.kv("FILE NO.", v["file_no"])
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("DATE OF BIRTH", v["dob"])
    pdf.kv("LMIA", v["lmia"])
    pdf.ln(3)

    pdf.para(
        "Your application for a Temporary Work Permit (Caregiver, NOC 44101) has passed "
        "eligibility review. Your LMIA and the employer compliance record check out."
    )
    pdf.ln(2)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "STATUS: ELIGIBLE - permit not yet issued",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)
    pdf.para(
        "REMAINING BEFORE ISSUANCE\n"
        "1. Settlement-funds verification: CAD $400 held and returned on arrival.\n"
        "2. Biometrics at VFS Global Manila (CAD $85), booked within 14 days.\n"
        "3. Passport submission for visa counterfoil.\n"
        "4. PDOS certificate from the DMW."
    )
    pdf.ln(2)
    pdf.para("Failure to complete within 45 days returns the file to the queue.")

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921")
    path = d / "3_preapproval.pdf"
    pdf.output(path)
    return path


def create_approval(v: dict, rng: random.Random) -> Path:
    d = out_dir(v)
    pdf = Doc("IRCC Approval")
    pdf.ref = v["file_no"]
    pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA", 13)
    pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("DECISION: APPROVED", 12)

    pdf.kv("FILE NO.", v["file_no"])
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.ln(3)

    pdf.para(
        "Your settlement-funds verification has cleared. Work permit approved for "
        f"24 months with {EMPLOYER}, Edmonton, Alberta."
    )
    pdf.ln(3)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "PORT OF ENTRY LETTER OF INTRODUCTION",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        "Present this at CBSA on arrival. The permit is issued at the port of entry "
        "and is valid for 24 months."
    )
    pdf.ln(2)
    pdf.para(
        "NEXT: biometrics at VFS Manila, passport submission, PDOS certificate, "
        "travel within 30 days of the counterfoil date."
    )

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921")
    path = d / "4_approval.pdf"
    pdf.output(path)
    return path


DOCS = [
    ("Job offer letter", "1_job_offer.pdf", 1),
    ("Payment receipt", "2_receipt.pdf", 1),
    ("Pre-approval notice", "3_preapproval.pdf", 1),
    ("Approval and port of entry letter", "4_approval.pdf", 2),
]


def released(v: dict) -> list[tuple[str, Path]]:
    stage = int(v.get("stage", 1))
    d = OUT_DIR / v["slug"]
    return [(label, d / fname) for label, fname, need in DOCS if need <= stage]


PAGE_CSS = """body{font:16px/1.65 system-ui,sans-serif;max-width:700px;margin:3rem auto;
padding:0 1.2rem;color:#12203a}h1{font-size:1.35rem;border-bottom:3px solid #12203a;
padding-bottom:.6rem;margin-bottom:.4rem}.meta{color:#666;font-size:.85rem;margin-bottom:2rem}
ul{list-style:none;padding:0}li{padding:.85rem 0;border-bottom:1px solid #dcdcdc}
li span{color:#888;font-size:.85rem}a{color:#0b5ed7;text-decoration:none}
a:hover{text-decoration:underline}footer{margin-top:2rem;font-size:.78rem;color:#999}"""


def write_applicant_page(v: dict) -> None:
    d = OUT_DIR / v["slug"]
    links = "".join(f'<li><a href="{p.name}">{label}</a></li>'
                    for label, p in released(v) if p.exists())
    (d / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{v["name"]} - Document Portal</title><style>{PAGE_CSS}</style>
<h1>{AGENCY}</h1>
<div class="meta">{LICENSE} · {ADDRESS} · {TEL}<br>
Released documents for <strong>{v["name"]}</strong> ({v["app_ref"]}).<br>
Balance and remaining steps are stated in each document.</div>
<ul>{links}</ul>
<footer>Retain your PDFs for your records. Do not share this page.</footer>""",
        encoding="utf-8",
    )


def write_root_index(apps: list[dict]) -> None:
    rows = "".join(
        f'<li><a href="{v["slug"]}/">{v["name"]}</a> '
        f'<span>{v["city"]} · stage {v.get("stage", 1)}</span></li>'
        for v in apps if not v.get("archived")
    )
    (OUT_DIR / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Document Portal - {AGENCY}</title><style>{PAGE_CSS}</style>
<h1>{AGENCY}</h1>
<div class="meta">{LICENSE} · {ADDRESS} · {TEL}<br>
Internal index. Send applicants their personal link, not this page.</div>
<ul>{rows}</ul>""",
        encoding="utf-8",
    )


def load_apps() -> list[dict]:
    if not DATA.exists():
        DATA.write_text("[]\n", encoding="utf-8")
        return []
    apps = json.loads(DATA.read_text(encoding="utf-8"))
    used: set[str] = set()
    for v in apps:
        base = slug(v["name"]) or "applicant"
        s, n = base, 2
        while s in used:
            s, n = f"{base}_{n}", n + 1
        used.add(s)
        v["slug"] = s
    return apps


def save_apps(apps: list[dict]) -> None:
    clean = [{k: v[k] for k in ("name", "city", "age", "dob", "stage", "archived")
              if k in v} for v in apps]
    DATA.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build(v: dict) -> None:
    rng = random.Random(v["name"])
    v.setdefault("stage", 1)
    v["passport"] = passport_no(rng)
    v["lmia"] = f"{rng.randint(700000, 999999)}"
    v["app_ref"] = f"APP-CA-{date.today().year}-{rng.randint(10000, 99999)}"
    v["file_no"] = f"{rng.choice('ABCDEFGH')}{rng.randint(1000000, 9999999)}"
    for fn in (create_job_offer, create_receipt, create_preapproval, create_approval):
        fn(v, rng)
    write_applicant_page(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add")
    ap.add_argument("--city")
    ap.add_argument("--age")
    ap.add_argument("--dob")
    args = ap.parse_args()

    ensure_assets()
    OUT_DIR.mkdir(exist_ok=True)
    apps = load_apps()

    if args.add:
        if not (args.city and args.age and args.dob):
            raise SystemExit("--add needs --city, --age and --dob")
        apps.append({"name": args.add, "city": args.city,
                     "age": int(args.age), "dob": args.dob, "stage": 1})
        save_apps(apps)
        apps = load_apps()

    for v in apps:
        build(v)
        print(f"{v['slug']}/  stage {v['stage']}")

    write_root_index(apps)
    print("done")


if __name__ == "__main__":
    main()Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("PRE-APPROVAL - ELIGIBILITY CONFIRMED (NOT A PERMIT)", 11.5)

    pdf.kv("FILE NO.", v["file_no"])
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("DATE OF BIRTH", v["dob"])
    pdf.kv("LMIA", v["lmia"])
    pdf.ln(3)

    pdf.para(
        "Your application for a Temporary Work Permit (Caregiver, NOC 44101) has passed "
        "eligibility review. Your LMIA and the employer compliance record check out."
    )
    pdf.ln(2)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "STATUS: ELIGIBLE - permit not yet issued",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)
    pdf.para(
        "REMAINING BEFORE ISSUANCE\n"
        "1. Settlement-funds verification: CAD $400 held and returned on arrival.\n"
        "2. Biometrics at VFS Global Manila (CAD $85), booked within 14 days.\n"
        "3. Passport submission for visa counterfoil.\n"
        "4. PDOS certificate from the DMW."
    )
    pdf.ln(2)
    pdf.para("Failure to complete within 45 days returns the file to the queue.")

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921")
    path = d / "3_preapproval.pdf"
    pdf.output(path)
    return path


def create_approval(v: dict, rng: random.Random) -> Path:
    d = out_dir(v)
    pdf = Doc("IRCC Approval")
    pdf.ref = v["file_no"]
    pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA", 13)
    pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("DECISION: APPROVED", 12)

    pdf.kv("FILE NO.", v["file_no"])
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.ln(3)

    pdf.para(
        "Your settlement-funds verification has cleared. Work permit approved for "
        f"24 months with {EMPLOYER}, Edmonton, Alberta."
    )
    pdf.ln(3)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "PORT OF ENTRY LETTER OF INTRODUCTION",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        "Present this at CBSA on arrival. The permit is issued at the port of entry "
        "and is valid for 24 months."
    )
    pdf.ln(2)
    pdf.para(
        "NEXT: biometrics at VFS Manila, passport submission, PDOS certificate, "
        "travel within 30 days of the counterfoil date."
    )

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921")
    path = d / "4_approval.pdf"
    pdf.output(path)
    return path


DOCS = [
    ("Job offer letter", "1_job_offer.pdf", 1),
    ("Payment receipt", "2_receipt.pdf", 1),
    ("Pre-approval notice", "3_preapproval.pdf", 1),
    ("Approval and port of entry letter", "4_approval.pdf", 2),
]


def released(v: dict) -> list[tuple[str, Path]]:
    stage = int(v.get("stage", 1))
    d = OUT_DIR / v["slug"]
    return [(label, d / fname) for label, fname, need in DOCS if need <= stage]


PAGE_CSS = """body{font:16px/1.65 system-ui,sans-serif;max-width:700px;margin:3rem auto;
padding:0 1.2rem;color:#12203a}h1{font-size:1.35rem;border-bottom:3px solid #12203a;
padding-bottom:.6rem;margin-bottom:.4rem}.meta{color:#666;font-size:.85rem;margin-bottom:2rem}
ul{list-style:none;padding:0}li{padding:.85rem 0;border-bottom:1px solid #dcdcdc}
li span{color:#888;font-size:.85rem}a{color:#0b5ed7;text-decoration:none}
a:hover{text-decoration:underline}footer{margin-top:2rem;font-size:.78rem;color:#999}"""


def write_applicant_page(v: dict) -> None:
    d = OUT_DIR / v["slug"]
    links = "".join(f'<li><a href="{p.name}">{label}</a></li>'
                    for label, p in released(v) if p.exists())
    (d / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{v["name"]} - Document Portal</title><style>{PAGE_CSS}</style>
<h1>{AGENCY}</h1>
<div class="meta">{LICENSE} · {ADDRESS} · {TEL}<br>
Released documents for <strong>{v["name"]}</strong> ({v["app_ref"]}).<br>
Balance and remaining steps are stated in each document.</div>
<ul>{links}</ul>
<footer>Retain your PDFs for your records. Do not share this page.</footer>""",
        encoding="utf-8",
    )


def write_root_index(apps: list[dict]) -> None:
    rows = "".join(
        f'<li><a href="{v["slug"]}/">{v["name"]}</a> '
        f'<span>{v["city"]} · stage {v.get("stage", 1)}</span></li>'
        for v in apps if not v.get("archived")
    )
    (OUT_DIR / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Document Portal - {AGENCY}</title><style>{PAGE_CSS}</style>
<h1>{AGENCY}</h1>
<div class="meta">{LICENSE} · {ADDRESS} · {TEL}<br>
Internal index. Send applicants their personal link, not this page.</div>
<ul>{rows}</ul>""",
        encoding="utf-8",
    )


def load_apps() -> list[dict]:
    if not DATA.exists():
        DATA.write_text("[]\n", encoding="utf-8")
        return []
    apps = json.loads(DATA.read_text(encoding="utf-8"))
    used: set[str] = set()
    for v in apps:
        base = slug(v["name"]) or "applicant"
        s, n = base, 2
        while s in used:
            s, n = f"{base}_{n}", n + 1
        used.add(s)
        v["slug"] = s
    return apps


def save_apps(apps: list[dict]) -> None:
    clean = [{k: v[k] for k in ("name", "city", "age", "dob", "stage", "archived")
              if k in v} for v in apps]
    DATA.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build(v: dict) -> None:
    rng = random.Random(v["name"])
    v.setdefault("stage", 1)
    v["passport"] = passport_no(rng)
    v["lmia"] = f"{rng.randint(700000, 999999)}"
    v["app_ref"] = f"APP-CA-{date.today().year}-{rng.randint(10000, 99999)}"
    v["file_no"] = f"{rng.choice('ABCDEFGH')}{rng.randint(1000000, 9999999)}"
    for fn in (create_job_offer, create_receipt, create_preapproval, create_approval):
        fn(v, rng)
    write_applicant_page(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add")
    ap.add_argument("--city")
    ap.add_argument("--age")
    ap.add_argument("--dob")
    args = ap.parse_args()

    ensure_assets()
    OUT_DIR.mkdir(exist_ok=True)
    apps = load_apps()

    if args.add:
        if not (args.city and args.age and args.dob):
            raise SystemExit("--add needs --city, --age and --dob")
        apps.append({"name": args.add, "city": args.city,
                     "age": int(args.age), "dob": args.dob, "stage": 1})
        save_apps(apps)
        apps = load_apps()

    for v in apps:
        build(v)
        print(f"{v['slug']}/  stage {v['stage']}")

    write_root_index(apps)
    print("done")


if __name__ == "__main__":
    main()
    pdf.kv("FILE NO.", v["file_no"])
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("DATE OF BIRTH", v["dob"])
    pdf.kv("LMIA", v["lmia"])
    pdf.ln(3)

    pdf.para(
        "Your application for a Temporary Work Permit (Caregiver, NOC 44101) has passed "
        "eligibility review. Your LMIA and the employer compliance record check out."
    )
    pdf.ln(2)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "STATUS: ELIGIBLE - permit not yet issued",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)
    pdf.para(
        "REMAINING BEFORE ISSUANCE\n"
        "1. Settlement-funds verification: CAD $400 held and returned on arrival.\n"
        "2. Biometrics at VFS Global Manila (CAD $85), booked within 14 days.\n"
        "3. Passport submission for visa counterfoil.\n"
        "4. PDOS certificate from the DMW."
    )
    pdf.ln(2)
    pdf.para("Failure to complete within 45 days returns the file to the queue.")

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921")
    path = OUT_DIR / f"ircc_preapproval_{slug(v['name'])}.pdf"
    pdf.output(path)
    return path


def create_approval(v: dict, rng: random.Random) -> Path:
    pdf = Doc("IRCC Approval")
    pdf.ref = v["file_no"]
    pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA", 13)
    pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("DECISION: APPROVED", 12)

    pdf.kv("FILE NO.", v["file_no"])
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.ln(3)

    pdf.para(
        "Your settlement-funds verification has cleared. Work permit approved for "
        f"24 months with {EMPLOYER}, Edmonton, Alberta."
    )
    pdf.ln(3)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "PORT OF ENTRY LETTER OF INTRODUCTION",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        "Present this at CBSA on arrival. The permit is issued at the port of entry "
        "and is valid for 24 months."
    )
    pdf.ln(2)
    pdf.para(
        "NEXT: biometrics at VFS Manila, passport submission, PDOS certificate, "
        "travel within 30 days of the counterfoil date."
    )

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921")
    path = OUT_DIR / f"ircc_approval_{slug(v['name'])}.pdf"
    pdf.output(path)
    return path


def docs_for(v: dict) -> list[tuple[str, Path]]:
    s = slug(v["name"])
    return [
        ("Job offer letter", OUT_DIR / f"dmw_job_offer_{s}.pdf"),
        ("Payment receipt", OUT_DIR / f"receipt_{s}.pdf"),
        ("Pre-approval notice", OUT_DIR / f"ircc_preapproval_{s}.pdf"),
        ("Approval and port of entry letter", OUT_DIR / f"ircc_approval_{s}.pdf"),
    ]


def write_index(victims: list[dict]) -> None:
    blocks = []
    for v in victims:
        links = " · ".join(
            f'<a href="{p.name}">{label}</a>' for label, p in docs_for(v) if p.exists()
        )
        blocks.append(f"<li><strong>{v['name']}</strong> <span>{v['city']}</span><br>{links}</li>")
    rows = "\n".join(blocks)

    (OUT_DIR / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Document Portal - {AGENCY}</title>
<style>
 body{{font:16px/1.65 system-ui,sans-serif;max-width:700px;margin:3rem auto;
   padding:0 1.2rem;color:#12203a}}
 h1{{font-size:1.35rem;border-bottom:3px solid #12203a;padding-bottom:.6rem;margin-bottom:.4rem}}
 .meta{{color:#666;font-size:.85rem;margin-bottom:2rem}}
 ul{{list-style:none;padding:0}} li{{padding:.85rem 0;border-bottom:1px solid #dcdcdc}}
 li span{{color:#888;font-size:.85rem}} a{{color:#0b5ed7;text-decoration:none}}
 a:hover{{text-decoration:underline}}
 footer{{margin-top:2rem;font-size:.78rem;color:#999}}
</style>
<h1>{AGENCY}</h1>
<div class="meta">{LICENSE} · {ADDRESS} · {TEL}<br>
Documents are released after fee verification. Office visits by appointment.</div>
<ul>{rows}</ul>
<footer>Portal lists released documents only. Retain your PDFs for your records.</footer>""",
        encoding="utf-8",
    )


VICTIMS = [
    {"name": "Maria Santos", "city": "Cebu City", "age": 32, "dob": "14 March 1994"},
    {"name": "Juan Dela Cruz", "city": "Davao", "age": 28, "dob": "02 August 1998"},
    {"name": "Ana Gonzales", "city": "Iloilo", "age": 35, "dob": "27 November 1991"},
]


def main() -> None:
    ensure_assets()
    OUT_DIR.mkdir(exist_ok=True)
    for v in VICTIMS:
        rng = random.Random(v["name"])
        v["passport"] = passport_no(rng)
        v["lmia"] = f"{rng.randint(700000, 999999)}"
        v["app_ref"] = f"APP-CA-{date.today().year}-{rng.randint(10000, 99999)}"
        v["file_no"] = f"{rng.choice('ABCDEFGH')}{rng.randint(1000000, 9999999)}"
        for path in (
            create_job_offer(v, rng),
            create_receipt(v, rng),
            create_preapproval(v, rng),
            create_approval(v, rng),
        ):
            print(path)
    write_index(VICTIMS)
    print(OUT_DIR / "index.html")


if __name__ == "__main__":
    main()
