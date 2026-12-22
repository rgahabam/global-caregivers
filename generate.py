#!/usr/bin/env python3
"""Build the document set for each applicant in applicants.json.

Install locally: pip install fpdf2 pillow
Add an applicant locally:
  python generate.py --add "Rosa Lim" --passport P9921337C \
      --address "44 Burgos St., Bacolod City 6100" --city Bacolod \
      --age 29 --dob "08 June 1997"

Stage 1 releases the offer alone. Stage 2 adds the receipt, pre-approval and
approval. Stage 3 adds the itinerary and arrival sheet and freezes the flight.
Set "archived": true to drop someone off the roster while keeping their page.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image, ImageDraw

OUT_DIR = Path("output")
ASSET_DIR = Path("assets")
DATA = Path("applicants.json")
LOGO = ASSET_DIR / "logo.png"
SIG = ASSET_DIR / "signature.png"
SIG2 = ASSET_DIR / "signature2.png"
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
LICENSE = "DMW-124-LB-07242026-R"
ADDRESS = "Suite 205, Legaspi Tower, 1000 Roxas Blvd., Manila"
TEL = "(02) 8123-4567"

FEE_LOCAL = 30300
FEE_CAD = 720
DEPOSIT_LOCAL = 12500
BALANCE_LOCAL = FEE_LOCAL - DEPOSIT_LOCAL

FLIGHT_LEAD = 3
START_LEAD = 5

NAVY = (18, 44, 82, 255)
INK = (24, 30, 48, 255)
RED = (216, 10, 26, 255)

PASSPORT_RE = re.compile(r"^[A-Z][0-9]{7}[A-Z]$")
TOKEN_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"

PICKUP_NAME = "R. Villanueva"
PICKUP_ROLE = "Settlement Officer, Northern Pines Care Home"
PICKUP_TEL = "+1 (780) 782-3341"
HOUSING = "11723 Jasper Avenue NW, Edmonton, AB T5K 0N2"

LEAF = [
    (0.500, 0.000), (0.440, 0.180), (0.320, 0.110), (0.355, 0.290),
    (0.180, 0.230), (0.255, 0.370), (0.030, 0.400), (0.215, 0.560),
    (0.170, 0.660), (0.450, 0.640), (0.430, 0.900), (0.500, 0.860),
    (0.570, 0.900), (0.550, 0.640), (0.830, 0.660), (0.785, 0.560),
    (0.970, 0.400), (0.745, 0.370), (0.820, 0.230), (0.645, 0.290),
    (0.680, 0.110), (0.560, 0.180),
]


# ---------------------------------------------------------------- assets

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


def make_signature(path: Path, seed: int) -> None:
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
        make_signature(SIG, 7)
    if not SIG2.exists():
        make_signature(SIG2, 19)


# ---------------------------------------------------------------- helpers

def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "applicant"


def token() -> str:
    return "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(5))


def folder(v: dict) -> str:
    return f"{slug(v['name'])}-{v['token']}"


def passport_no(rng: random.Random) -> str:
    return "P" + "".join(rng.choice("0123456789") for _ in range(7)) + rng.choice(
        "ABCDEFGHJKLMNPQRSTUVWXYZ"
    )


# ---------------------------------------------------------------- document base

class Doc(FPDF):
    ref = ""
    letterhead = True

    def __init__(self, title: str = "Official Document", letterhead: bool = True):
        super().__init__(format="A4")
        self.letterhead = letterhead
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
        if not self.letterhead:
            self.set_font(FAMILY, "", 7.5)
            self.set_text_color(110, 110, 110)
            self.cell(0, 5, f"File {self.ref}", align="R",
                      new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.set_text_color(0, 0, 0)
            self.ln(7)
            self.set_font(FAMILY, "", 11)
            return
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
        if not self.letterhead:
            return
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

    def sign_block(self, name: str, title: str, sig: Path = SIG):
        self.ln(16)
        y = self.get_y()
        self.image(str(sig), x=self.l_margin + 1, y=y - 15, w=42)
        self.set_draw_color(60, 60, 60)
        self.line(self.l_margin, y, self.l_margin + 60, y)
        self.ln(2)
        self.set_font(FAMILY, "B", 10)
        self.cell(0, 5, name, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FAMILY, "", 9)
        self.cell(0, 5, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def out_dir(v: dict) -> Path:
    d = OUT_DIR / folder(v)
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- documents

def create_job_offer(v: dict, rng: random.Random, day: date, flight: date | None) -> None:
    d = out_dir(v)
    pdf = Doc("Job Offer Letter")
    pdf.ref = v["app_ref"]
    pdf.add_page()
    pdf.h1("JOB OFFER LETTER")

    pdf.kv("DATE", day.strftime("%d %B %Y"))
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT NO.", v["passport"])
    pdf.kv("ADDRESS", v["address"])
    pdf.ln(4)

    pdf.para(f"Dear {v['name']},")
    pdf.ln(1)
    pdf.para(
        f"We are pleased to offer you the position of CAREGIVER with {EMPLOYER}, "
        "Edmonton, Alberta, following your successful interview."
    )

    start = (flight + timedelta(days=START_LEAD)) if flight else (day + timedelta(days=60))

    pdf.ln(3)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "EMPLOYMENT DETAILS", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.kv("Position", "Caregiver (NOC 44101, TEER 4)")
    pdf.kv("Employer", EMPLOYER)
    pdf.kv("LMIA No.", v["lmia"])
    pdf.kv("Location", "Edmonton, Alberta, Canada")
    pdf.kv("Salary", "CAD $25.00 per hour, 40 hours per week")
    pdf.kv("Contract", "24 months, renewable")
    pdf.kv("Start date", start.strftime("%d %B %Y"))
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
        f"PLACEMENT FEE: PHP {FEE_LOCAL:,} (CAD ${FEE_CAD}), payable to {AGENCY} - "
        "IRCC work permit fee (CAD $155), open permit holder fee (CAD $100), "
        "biometrics (CAD $85), agency handling (CAD $380). Refundable in full if "
        "the work permit is refused."
    )

    pdf.sign_block("Maria Reyes", "HR Coordinator")
    pdf.output(d / "1_job_offer.pdf")


def create_receipt(v: dict, rng: random.Random, day: date) -> None:
    d = out_dir(v)
    pdf = Doc("Payment Receipt")
    pdf.ref = f"OR-{rng.randint(100000, 999999)}"
    pdf.add_page()
    pdf.h1("ACKNOWLEDGEMENT RECEIPT", 14)
    pdf.sub("Issued for the first installment of the processing fee")

    pdf.kv("DATE", day.strftime("%d %B %Y"))
    pdf.kv("RECEIVED FROM", v["name"])
    pdf.kv("PASSPORT NO.", v["passport"])
    pdf.kv("APPLICATION REF.", v["app_ref"])
    pdf.kv("PARTICULARS", "Part payment, placement fee, first installment, caregiver placement")
    pdf.kv("AMOUNT", f"PHP {DEPOSIT_LOCAL:,.2f}")
    pdf.kv("MODE", "GCash")
    pdf.ln(3)

    pdf.para(
        f"Received the amount stated above, part payment of the placement fee of "
        f"PHP {FEE_LOCAL:,} (CAD ${FEE_CAD}). Balance remaining: PHP {BALANCE_LOCAL:,}, "
        "payable before travel."
    )
    pdf.ln(2)
    pdf.para(
        "Settlement-funds verification (CAD $400) is separate from the placement fee "
        "and is returned on arrival. The processing fee is refundable in full if the "
        "work permit is refused by IRCC. Keep this receipt; it is required with your "
        "passport submission."
    )

    pdf.sign_block("Maria Reyes", "HR Coordinator")
    pdf.output(d / "2_receipt.pdf")


def create_preapproval(v: dict, rng: random.Random, day: date) -> None:
    d = out_dir(v)
    pdf = Doc("IRCC Pre-Approval", letterhead=False)
    pdf.ref = v["file_no"]
    pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA", 13)
    pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("PRE-APPROVAL - ELIGIBILITY CONFIRMED (NOT A PERMIT)", 11.5)

    pdf.kv("DATE", day.strftime("%d %B %Y"))
    pdf.kv("FILE NO.", v["file_no"])
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("ADDRESS", v["address"])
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

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921", SIG2)
    pdf.output(d / "3_preapproval.pdf")


def create_approval(v: dict, rng: random.Random, day: date) -> None:
    d = out_dir(v)
    pdf = Doc("IRCC Approval", letterhead=False)
    pdf.ref = v["file_no"]
    pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA", 13)
    pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("DECISION: APPROVED", 12)

    pdf.kv("DATE", day.strftime("%d %B %Y"))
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

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921", SIG2)
    pdf.output(d / "4_approval.pdf")


def create_itinerary(v: dict, rng: random.Random, flight: date) -> None:
    d = out_dir(v)
    ticket = "079-" + "".join(rng.choice("0123456789") for _ in range(10))

    pdf = Doc("Itinerary and E-Ticket")
    pdf.ref = v["pnr"]
    pdf.add_page()
    pdf.h1("ELECTRONIC TICKET AND ITINERARY", 13)
    pdf.sub(f"Booking reference {v['pnr']}  |  Ticket {ticket}  |  Issued "
            f"{(flight - timedelta(days=FLIGHT_LEAD)).strftime('%d %B %Y')}")

    pdf.kv("PASSENGER", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("TICKET NO.", ticket)
    pdf.kv("BOOKING REF.", v["pnr"])
    pdf.kv("FARE", "Prepaid by employer - no charge at check-in")
    pdf.kv("BAGGAGE", "2 pieces x 23 kg checked, 1 x 7 kg cabin")
    pdf.ln(4)

    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "OUTBOUND - MANILA TO EDMONTON", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)
    pdf.kv("SEGMENT 1", f"PR116  Manila (MNL) T2 -> Vancouver (YVR)  "
                        f"{flight.strftime('%d %b %Y')}  23:55 - 22:55")
    pdf.kv("SEGMENT 2", f"AC244  Vancouver (YVR) -> Edmonton (YEG)  "
                        f"{(flight + timedelta(days=1)).strftime('%d %b %Y')}  01:15 - 03:50")
    pdf.kv("CONNECTION", "YVR, 2h 20m, international to domestic transfer")
    pdf.ln(3)

    pdf.para(
        "Check in at Manila Terminal 2, three hours before departure. Present this "
        "itinerary and your passport with the visa counterfoil. Baggage is tagged "
        "through to Edmonton."
    )
    pdf.ln(2)
    pdf.para(
        "At Vancouver, follow signs for Domestic Connections and clear CBSA before "
        "proceeding to the Edmonton gate. Do not exit the terminal."
    )
    pdf.ln(2)
    pdf.para("Reconfirm the booking 24 hours before departure. "
             f"Quoting {v['pnr']} to any PAL office works.")

    pdf.output(d / "5_itinerary.pdf")


def create_arrival(v: dict, flight: date) -> None:
    d = out_dir(v)
    landed = flight + timedelta(days=1)

    pdf = Doc("Arrival and Pickup Instructions")
    pdf.ref = v["app_ref"]
    pdf.add_page()
    pdf.h1("ARRIVAL AND PICKUP INSTRUCTIONS", 13)
    pdf.sub(f"Edmonton International (YEG)  |  {landed.strftime('%d %B %Y')}, 03:50")

    pdf.kv("ARRIVING", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("FLIGHT", f"AC244 from Vancouver, booking {v['pnr']}")
    pdf.kv("MEETS YOU", f"{PICKUP_NAME}, {PICKUP_ROLE}")
    pdf.kv("CONTACT", PICKUP_TEL)
    pdf.kv("HOUSING", HOUSING)
    pdf.ln(3)

    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "AT THE AIRPORT", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        "1. Clear CBSA. Present your passport with the counterfoil and the port of "
        "entry letter. The permit is printed at the desk.\n"
        "2. Collect your bags from the carousel.\n"
        "3. Exit into the arrivals hall and look for a sign with your name.\n"
        "4. If nobody is there after 20 minutes, call the number above."
    )
    pdf.ln(3)

    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "KEEP IN HAND AT THE DESK", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        f"- Passport, visa counterfoil\n- Port of entry letter (file {v['file_no']})\n"
        f"- Job offer, LMIA {v['lmia']}\n- PDOS certificate\n"
        "- This sheet, showing the housing address"
    )
    pdf.ln(3)

    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "FIRST 48 HOURS", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        f"- Housing at {HOUSING}. Shared, utilities included, keys handed over on arrival.\n"
        "- Bring the permit to the office on the first working day for payroll.\n"
        "- Apply for a Social Insurance Number at Service Canada, 2nd floor, "
        "Canada Place, 9700 Jasper Avenue.\n"
        "- Alberta health card application is filed by the employer."
    )
    pdf.ln(3)
    pdf.para("Keep this sheet with your documents until payroll is set up.")

    pdf.output(d / "6_arrival.pdf")


DOCS = [
    ("Job offer letter", "1_job_offer.pdf", 1),
    ("Payment receipt", "2_receipt.pdf", 2),
    ("Pre-approval notice", "3_preapproval.pdf", 2),
    ("Approval and port of entry letter", "4_approval.pdf", 2),
    ("Itinerary and e-ticket", "5_itinerary.pdf", 3),
    ("Arrival and pickup instructions", "6_arrival.pdf", 3),
]


def released(v: dict) -> list[tuple[str, Path]]:
    stage = int(v.get("stage", 1))
    d = OUT_DIR / folder(v)
    return [(label, d / fname) for label, fname, need in DOCS if need <= stage]


# ---------------------------------------------------------------- pages

PAGE_CSS = """body{font:16px/1.65 system-ui,sans-serif;max-width:700px;margin:3rem auto;
padding:0 1.2rem;color:#12203a}h1{font-size:1.35rem;border-bottom:3px solid #12203a;
padding-bottom:.6rem;margin-bottom:.4rem}.meta{color:#666;font-size:.85rem;margin-bottom:2rem}
ul{list-style:none;padding:0}li{padding:.85rem 0;border-bottom:1px solid #dcdcdc}
li span{color:#888;font-size:.85rem}a{color:#0b5ed7;text-decoration:none}
a:hover{text-decoration:underline}footer{margin-top:2rem;font-size:.78rem;color:#999}"""


def write_applicant_page(v: dict) -> None:
    d = out_dir(v)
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
        f'<li><a href="{folder(v)}/">{v["name"]}</a> '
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


# ---------------------------------------------------------------- data

def load_apps() -> tuple[list[dict], bool]:
    if not DATA.exists():
        DATA.write_text("[]\n", encoding="utf-8")
        return [], False
    apps = json.loads(DATA.read_text(encoding="utf-8"))
    dirty = False
    for v in apps:
        if not v.get("token"):
            v["token"] = token()
            dirty = True
    return apps, dirty


SAVE_KEYS = ("name", "passport", "address", "city", "age", "dob", "stage",
             "archived", "issued", "approved", "flight_date", "pnr", "token")


def save_apps(apps: list[dict]) -> None:
    clean = [{k: v[k] for k in SAVE_KEYS if k in v} for v in apps]
    DATA.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- build

def build(v: dict) -> bool:
    rng = random.Random(v["name"])
    v.setdefault("stage", 1)
    dirty = False

    if not v.get("passport"):
        v["passport"] = passport_no(rng)
        dirty = True

    if "issued" not in v:
        v["issued"] = date.today().isoformat()
        dirty = True
    issued = date.fromisoformat(v["issued"])

    if int(v["stage"]) >= 3 and "approved" not in v:
        v["approved"] = (issued + timedelta(days=12)).isoformat()
        dirty = True
    approved = (date.fromisoformat(v["approved"]) if v.get("approved")
                else issued + timedelta(days=12))

    v["lmia"] = f"{rng.randint(700000, 999999)}"
    v["app_ref"] = f"APP-CA-{issued.year}-{rng.randint(10000, 99999)}"
    v["file_no"] = f"{rng.choice('ABCDEFGH')}{rng.randint(1000000, 9999999)}"

    if int(v["stage"]) >= 4:
        if ("flight_date" not in v
                or date.fromisoformat(v["flight_date"]) <= date.today()):
            v["flight_date"] = (date.today() + timedelta(days=FLIGHT_LEAD)).isoformat()
            v["pnr"] = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
                               for _ in range(6))
            dirty = True
    flight = date.fromisoformat(v["flight_date"]) if v.get("flight_date") else None

    create_job_offer(v, rng, issued, flight)
    create_receipt(v, rng, issued + timedelta(days=2))
    create_preapproval(v, rng, issued + timedelta(days=4))
    create_approval(v, rng, approved)

    if flight:
        create_itinerary(v, rng, flight)
        create_arrival(v, flight)

    write_applicant_page(v)
    return dirty


# ---------------------------------------------------------------- entry

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add")
    ap.add_argument("--passport")
    ap.add_argument("--address")
    ap.add_argument("--city")
    ap.add_argument("--age")
    ap.add_argument("--dob")
    args = ap.parse_args()

    ensure_assets()
    OUT_DIR.mkdir(exist_ok=True)
    apps, dirty = load_apps()

    if args.add:
        missing = [f"--{k}" for k in ("passport", "address", "city", "age", "dob")
                   if not getattr(args, k)]
        if missing:
            raise SystemExit(f"--add needs {', '.join(missing)}")

        passport = args.passport.strip().upper()
        if not PASSPORT_RE.match(passport):
            raise SystemExit(f"--passport must look like P1234567A, got {passport!r}")
        if any(v.get("passport") == passport for v in apps):
            raise SystemExit(f"passport {passport} is already on the list")

        try:
            born = datetime.strptime(args.dob, "%d %B %Y").date()
        except ValueError:
            raise SystemExit(f"--dob must look like '08 June 1997', got {args.dob!r}")
        try:
            age = int(args.age)
        except ValueError:
            raise SystemExit(f"--age must be a number, got {args.age!r}")
        if abs((date.today() - born).days // 365 - age) > 1:
            raise SystemExit("--age and --dob disagree")

        apps.append({
            "name": args.add.strip(),
            "passport": passport,
            "address": args.address.strip(),
            "city": args.city.strip(),
            "age": age,
            "dob": args.dob.strip(),
            "stage": 1,
            "token": token(),
        })
        save_apps(apps)
        apps, _ = load_apps()
        dirty = True

    for v in apps:
        dirty |= build(v)
        print(f"{folder(v)}/  stage {v['stage']}")

    if dirty:
        save_apps(apps)

    write_root_index(apps)
    print("done")


if __name__ == "__main__":
    main()
