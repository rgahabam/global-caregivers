#!/usr/bin/env python3
"""Build the document set for each applicant in applicants.json.

Install locally: pip install fpdf2 pillow
Add an applicant locally:
  python generate.py --add "Rosa Lim" --passport P9921337C \
      --address "44 Burgos St., Bacolod City 6100" --city Bacolod \
      --age 29 --dob "08 June 1997"

Remove one (also deletes the folder and the roster row):
  python generate.py --cancel "Rosa Lim"

List the page passwords and the office password:
  python generate.py --show

Stages: 1 offer. 2 receipt. 3 pre-approval. 4 approval, itinerary and arrival
sheet, and the flight is frozen. Documents above the current stage are deleted
on rebuild, so a guessable filename can't leak a later stage.
Set "archived": true to drop someone off the roster while keeping their page.

Everything the browser reads is written under output/, so output/ deploys on its
own. output/index.html is the home page and output/applicants.html is the roster.

The roster is office-only. output/applicants.html sits behind the office
password in admin.txt and is no longer linked from the home page. The public
roster is a fixed 46 numbered rows out of 50 slots, so the open place is always
visible. A new applicant enters at the tail and the earliest falls off once the
list is full. The roster and its PDF live on applicants.html.

Each applicant's own page sits behind a password generated at intake. It is
printed to the console on every run, listed by --show, and dumped to
passwords.txt at the repo root. The roster shows nothing but number, name, age
and city.

A second, twelve-character office password is generated per applicant. The LMIA
decision letter is the employer's record and sits behind that gate, not the
worker's. Both are printed together, so keep the console output or passwords.txt
private.

The placement fee is the employer's. The worker pays processing (stage 1) and
IRCC's own charges (stage 2), which are held and returned on arrival. Only the
handling charge inside stage 2 is retained.

Identifiers are seeded per field from the name, never from draw order, so
adding a passport to one applicant cannot shift another's LMIA.

Payment is recorded as GCash with no payee name; the receipt names the mode
only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import secrets
import shutil
from base64 import b64encode
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image, ImageDraw

OUT_DIR = Path("output")
HOME_PAGE = OUT_DIR / "index.html"
ROSTER_PAGE = OUT_DIR / "applicants.html"
ASSET_DIR = Path("assets")
DATA = Path("applicants.json")
KEYS = Path("passwords.txt")
ADMIN = Path("admin.txt")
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
LICENSE_VALID_UNTIL = date(2032, 7, 24)
ADDRESS = "Suite 205, Legaspi Tower, 1000 Roxas Blvd., Manila"
TEL = "(02) 8123-4567"

# One rate, dated, printed on the offer. The peso figures are the contract;
# the CAD lines are informational, so FX drift is not passed on later.
RATE = 44.50
RATE_DATE = "23 December 2026"

# Stage 1 is peso-native: DMW filing, notarisation, courier are peso costs.
STAGE1_LOCAL = 12_500

# Stage 2 is IRCC's own charges, plus one agency handling line.
GOVERNMENT_ITEMS = [
    ("IRCC work permit fee", 155),
    ("Open work permit holder fee", 100),
    ("Biometrics", 85),
]
HANDLING_CAD = 60

GOVERNMENT_CAD = sum(c for _, c in GOVERNMENT_ITEMS)          # 340
SETTLEMENT_CAD = GOVERNMENT_CAD + HANDLING_CAD                # 400
SETTLEMENT_LOCAL = round(SETTLEMENT_CAD * RATE)               # 17,800
GOVERNMENT_LOCAL = round(GOVERNMENT_CAD * RATE)               # 15,130

FEE_LOCAL = STAGE1_LOCAL + SETTLEMENT_LOCAL                   # 30,300
BALANCE_LOCAL = SETTLEMENT_LOCAL
STAGE1_CAD = round(STAGE1_LOCAL / RATE)                       # 281
FEE_CAD = STAGE1_CAD + SETTLEMENT_CAD                         # 681

FLIGHT_LEAD = 3
START_LEAD = 5

STAGE_MODEL = 2

# The roster is a fixed block of rows inside a larger pool of slots. Newest
# entry joins the tail, the earliest falls off. The page and the PDF are always
# the same window.
ROSTER_MAX = 46
SLOTS_TOTAL = 50

# The decision stage is the gate for the stronger label.
STATUS_STAGE = 4

NAVY = (18, 44, 82, 255)
INK = (24, 30, 48, 255)
RED = (216, 10, 26, 255)
GREEN = (14, 110, 60, 255)
MUTED = (60, 76, 120, 255)

PASSPORT_RE = re.compile(r"^[A-Z][0-9]{7}[A-Z]$")
TOKEN_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
PASSWORD_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"

PICKUP_NAME = "R. Villanueva"
PICKUP_ROLE = "Settlement Officer, Northern Pines Care Home"
PICKUP_TEL = "+1 (780) 782-3341"
HOUSING = "11723 Jasper Avenue NW, Edmonton, AB T5K 0N2"

# ESDC/Service Canada letter constants. Fixed to the employer, not per applicant.
CRA_BN = "7399184420"
EMPLOYER_ADDR_LINES = ("10425 111 Avenue NW", "EDMONTON,", "AB T5H 4G6.")
EMPLOYER_ADDR_ONE = "10425 111 Avenue NW Edmonton, AB T5H 4G6. Canada."
CONTACT_NAME = "BERGSTROM"
CONTACT_TEL = "+17804217740"
CONTACT_TITLE = "ADMINISTRATOR"
LMIA_RECEIVED = "June 30th 2026"
LMIA_ISSUED = date(2026, 7, 2)
LMIA_EXPIRY = date(2028, 7, 1)
LMIA_VALIDITY = "01-July-2028"
LMIA_POSITIONS = 12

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


def password() -> str:
    """Per-applicant page password. Sent by the office, never printed on a page."""
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(10))


def office_password() -> str:
    """Second password, office only. The LMIA copy is the employer's."""
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(12))


def admin_password() -> str:
    """Roster password. One for the whole build, not per applicant."""
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(16))


def get_admin() -> str:
    """Read admin.txt, creating it on first run. Never regenerated after that."""
    if ADMIN.exists():
        stored = ADMIN.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    fresh = admin_password()
    ADMIN.write_text(fresh + "\n", encoding="utf-8")
    return fresh


def folder(v: dict) -> str:
    return f"{slug(v['name'])}-{v['token']}"


def out_dir(v: dict) -> Path:
    d = OUT_DIR / folder(v)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _seeded(v: dict, *parts: str) -> random.Random:
    return random.Random("|".join([v["name"], *parts]))


def passport_no(v: dict) -> str:
    rng = _seeded(v, "passport")
    return "P" + "".join(rng.choice("0123456789") for _ in range(7)) + rng.choice(
        "ABCDEFGHJKLMNPQRSTUVWXYZ"
    )


def lmia_no(v: dict) -> str:
    """ESDC format: 3UC, a check digit, six letters, seven digits."""
    rng = _seeded(v, "lmia")
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    return ("3UC" + rng.choice("0123456789")
            + "".join(rng.choice(letters) for _ in range(6))
            + "".join(rng.choice("0123456789") for _ in range(7)))


def receipt_no(v: dict) -> str:
    rng = _seeded(v, "receipt")
    return "AR-2026-" + "".join(rng.choice("0123456789") for _ in range(5))


def _pnr(v: dict) -> str:
    rng = _seeded(v, "pnr", v.get("flight_date", ""))
    return "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))


def _ticket(v: dict) -> str:
    rng = _seeded(v, "ticket", v.get("flight_date", ""))
    return "079-" + "".join(rng.choice("0123456789") for _ in range(10))


def roster(apps: list[dict]) -> list[dict]:
    """The office window: live applicants only, newest last, capped."""
    live = [v for v in apps if not v.get("archived")]
    return live[-ROSTER_MAX:]


def status(v: dict) -> str:
    """Qualified until the decision issues; approved from stage 4 on."""
    return "APPROVED" if int(v.get("stage", 1)) >= STATUS_STAGE else "QUALIFIED"


# ---------------------------------------------------------------- document base

class Doc(FPDF):
    ref = ""
    rev = 1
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
        self.cell(0, 5, f"Issued electronically - verify licence {LICENSE} - "
                        f"Ref {self.ref} - Rev {self.rev}", align="C")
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

    def head(self, text: str):
        self.set_font(FAMILY, "B", 10.5)
        self.cell(0, 6, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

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


# ---------------------------------------------------------------- documents

def create_job_offer(v: dict, day: date, start_text: str) -> None:
    d = out_dir(v)
    pdf = Doc("Job Offer Letter")
    pdf.ref = v["app_ref"]
    pdf.rev = int(v.get("revision", 1))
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

    pdf.ln(3)
    pdf.head("EMPLOYMENT DETAILS")
    pdf.kv("Position", "Caregiver (NOC 44101, TEER 4)")
    pdf.kv("Employer", EMPLOYER)
    pdf.kv("LMIA No.", v["lmia"])
    pdf.kv("Location", "Edmonton, Alberta, Canada")
    pdf.kv("Salary", "CAD $25.00 per hour, 40 hours per week")
    pdf.kv("Contract", "24 months, renewable")
    pdf.kv("Start date", start_text)
    pdf.kv("Accommodation", "Provided by employer, shared, utilities included")

    pdf.ln(3)
    pdf.head("CONDITIONS")
    pdf.para(
        "1. Approval of a Canadian work permit by IRCC.\n"
        "2. Payment of the two stages in the fee schedule below - stage 1 on "
        "acceptance, stage 2 at biometrics. The placement fee is the employer's.\n"
        "3. Medical clearance from an IRCC panel physician.\n"
        "4. Signed contract returned within 15 days of this letter."
    )

    # Fee schedule. The placement fee is stated once, as the employer's, so
    # nothing on this page can be read as a worker-paid placement fee.
    pdf.ln(3)
    pdf.head("FEES")
    pdf.para(
        "PLACEMENT FEE: paid by the employer. It is not part of the amounts below "
        "and is not charged to you."
    )
    pdf.para(
        f"Stage 1, processing: PHP {STAGE1_LOCAL:,} (approx. CAD ${STAGE1_CAD}). "
        "DMW filing, IRCC filing, notarisation, courier. Due on acceptance."
    )
    pdf.para(
        f"Stage 2, settlement funds: PHP {SETTLEMENT_LOCAL:,}. "
        + "; ".join(f"{label} CAD ${amount}" for label, amount in GOVERNMENT_ITEMS)
        + f"; agency handling CAD ${HANDLING_CAD}. Converted at {RATE:.2f} on "
        f"{RATE_DATE}; the peso figures above are fixed and are not adjusted if the "
        "rate moves. Due at the biometrics stage."
    )
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, f"TOTAL: PHP {FEE_LOCAL:,} (approx. CAD ${FEE_CAD})",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        f"Of stage 2, the government portion (PHP {GOVERNMENT_LOCAL:,}) is held and "
        "returned to you on arrival. The handling charge is retained. Both stages "
        "are refunded in full if the work permit is refused."
    )

    pdf.sign_block("Maria Reyes", "HR Coordinator")
    pdf.output(d / "1_job_offer.pdf")


def create_receipt(v: dict, day: date) -> None:
    d = out_dir(v)
    pdf = Doc("Payment Receipt")
    pdf.ref = v["receipt_no"]
    pdf.rev = int(v.get("revision", 1))
    pdf.add_page()
    pdf.h1("ACKNOWLEDGEMENT RECEIPT", 14)
    pdf.sub("Stage 1 of 2 - processing")

    # Cleared before any figure appears, so the amount below cannot be read
    # as a placement fee.
    pdf.set_font(FAMILY, "B", 10)
    pdf.multi_cell(0, 5.5,
                   "PLACEMENT FEE: paid by the employer. Not part of the amount "
                   "below, and not charged to you.",
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    pdf.kv("DATE", day.strftime("%d %B %Y"))
    pdf.kv("RECEIVED FROM", v["name"])
    pdf.kv("PASSPORT NO.", v["passport"])
    pdf.kv("APPLICATION REF.", v["app_ref"])
    pdf.kv("PARTICULARS", "Processing (stage 1 of 2) - DMW filing, IRCC filing, "
                          "notarisation, courier")
    pdf.kv("AMOUNT", f"PHP {STAGE1_LOCAL:,.2f}")
    pdf.kv("MODE", "GCash")
    pdf.ln(3)

    pdf.para(
        f"Received in full the stage 1 amount of PHP {STAGE1_LOCAL:,.2f}. "
        "Stage 1 is settled; nothing further is due on it."
    )
    pdf.ln(2)

    pdf.head("STAGE 2 - OUTSTANDING")
    pdf.para(
        f"PHP {BALANCE_LOCAL:,} (approx. CAD ${SETTLEMENT_CAD}), payable at the "
        "biometrics stage. Of this, PHP "
        f"{GOVERNMENT_LOCAL:,} is IRCC's own charge - work permit fee, open work "
        "permit holder fee and biometrics - which is held and returned to you on "
        f"arrival. The remaining PHP {BALANCE_LOCAL - GOVERNMENT_LOCAL:,} "
        f"(CAD ${HANDLING_CAD}) is our handling charge for the paperwork and is "
        "retained."
    )
    pdf.ln(2)
    pdf.para("If the permit is refused, both stages are refunded in full.")
    pdf.ln(2)
    pdf.para("Keep this receipt. It is required with your passport submission.")

    pdf.sign_block("Maria Reyes", "HR Coordinator")
    pdf.output(d / "2_receipt.pdf")


def create_preapproval(v: dict, day: date) -> None:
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
    pdf.head("STATUS: ELIGIBLE - permit not yet issued")
    pdf.ln(1)
    pdf.para(
        "SETTLEMENT FUNDS RECEIVED\n"
        f"PHP {SETTLEMENT_LOCAL:,} (approx. CAD ${SETTLEMENT_CAD}) has been received "
        "and is held. The government portion is returned to you on arrival; the "
        "handling charge is retained. These are IRCC's charges and are not a "
        "placement fee - the placement fee is the employer's."
    )
    pdf.ln(2)
    pdf.para(
        "REMAINING BEFORE ISSUANCE\n"
        "1. Biometrics appointment at VFS Global Manila, booked within 14 days.\n"
        "2. Passport submission for visa counterfoil.\n"
        "3. PDOS certificate from the DMW."
    )
    pdf.ln(2)
    pdf.para("Failure to complete within 45 days returns the file to the queue.")

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921", SIG2)
    pdf.output(d / "3_preapproval.pdf")


def create_approval(v: dict, day: date) -> None:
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
        "Your biometrics and settlement funds have cleared. Work permit approved for "
        f"24 months with {EMPLOYER}, Edmonton, Alberta."
    )
    pdf.ln(3)
    pdf.head("PORT OF ENTRY LETTER OF INTRODUCTION")
    pdf.para(
        "Present this at CBSA on arrival. The permit is issued at the port of entry "
        "and is valid for 24 months."
    )
    pdf.ln(2)
    pdf.para(
        "NEXT: passport submission, PDOS certificate, travel within 30 days of the "
        "counterfoil date."
    )

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921", SIG2)
    pdf.output(d / "4_approval.pdf")


def create_itinerary(v: dict, day: date) -> None:
    d = out_dir(v)
    dep = _seeded(v, "depart", v["flight_date"])
    pdf = Doc("Travel Itinerary")
    pdf.ref = v["app_ref"]
    pdf.rev = int(v.get("revision", 1))
    pdf.add_page()
    pdf.h1("TRAVEL ITINERARY")
    pdf.sub("Present this with your passport at check-in. All times are local.")

    pdf.kv("PASSENGER", v["name"])
    pdf.kv("PASSPORT NO.", v["passport"])
    pdf.kv("BOOKING REF. (PNR)", _pnr(v))
    pdf.kv("TICKET NO.", _ticket(v))
    pdf.ln(3)

    pdf.head("ROUTING")
    rows = [
        ("PR 116", "Manila MNL", "Vancouver YVR",
         f"{v['flight_date']}  {20 + dep.randrange(0, 3):02d}:{dep.choice(['15', '35', '50'])}",
         f"{v['flight_date']}  18:{dep.choice(['05', '20', '40'])}"),
        ("AC 8124", "Vancouver YVR", "Edmonton YEG",
         f"{v['flight_date']}  {20 + dep.randrange(0, 2):02d}:{dep.choice(['10', '25', '45'])}",
         f"{v['flight_date']}  {22 + dep.randrange(0, 2):02d}:{dep.choice(['00', '15', '30'])}"),
    ]
    # 20 + 30 + 32 + 42 + 40 = 164mm inside a 170mm text column.
    cols = (20, 30, 32, 42, 40)
    pdf.set_font(FAMILY, "B", 8.5)
    for w, txt in zip(cols, ("FLIGHT", "FROM", "TO", "DEPARTS", "ARRIVES")):
        pdf.cell(w, 6, txt)
    pdf.ln()
    pdf.set_font(FAMILY, "", 9)
    for f, frm, to, dep_t, arr_t in rows:
        for w, txt in zip(cols, (f, frm, to, dep_t, arr_t)):
            pdf.cell(w, 6, txt)
        pdf.ln()
    pdf.ln(3)

    pdf.kv("BAGGAGE", "2 checked pieces, 23 kg each, 1 cabin piece 7 kg")
    pdf.kv("CHECK-IN", "3 hours before departure at MNL Terminal 1")
    pdf.ln(3)

    pdf.head("ON ARRIVAL AT EDMONTON")
    pdf.para(
        f"{PICKUP_NAME} ({PICKUP_ROLE}) meets you at the arrivals hall, "
        f"tel {PICKUP_TEL}. If you cannot find him, call before leaving the hall. "
        f"You are taken directly to {HOUSING}. See the arrival sheet."
    )
    pdf.ln(2)
    pdf.para(
        "Reconfirm the booking 24 hours before departure. A no-show is rebooked at "
        "your cost."
    )
    pdf.sign_block("Maria Reyes", "HR Coordinator")
    pdf.output(d / "4_itinerary.pdf")


def create_arrival_sheet(v: dict, day: date) -> None:
    d = out_dir(v)
    pdf = Doc("Arrival Sheet")
    pdf.ref = v["app_ref"]
    pdf.rev = int(v.get("revision", 1))
    pdf.add_page()
    pdf.h1("ARRIVAL SHEET", 14)
    pdf.sub("Keep this on you, not in checked baggage.")

    pdf.kv("NAME", v["name"])
    pdf.kv("ARRIVAL", f"{v['flight_date']} - Edmonton YEG, AC 8124")
    pdf.kv("LMIA No.", v["lmia"])
    pdf.kv("FILE NO.", v["file_no"])
    pdf.ln(3)

    pdf.head("PICK-UP")
    pdf.kv("Contact", PICKUP_NAME)
    pdf.kv("Role", PICKUP_ROLE)
    pdf.kv("Telephone", PICKUP_TEL)
    pdf.kv("Housing", HOUSING)
    pdf.ln(3)

    pdf.head("AT THE PORT OF ENTRY (CBSA)")
    pdf.para(
        "1. Queue as a worker, not a visitor. Say: work permit, caregiver.\n"
        "2. Hand over passport, the approval letter and this sheet.\n"
        "3. Answer only what is asked. Do not volunteer the fee schedule.\n"
        "4. The permit is printed at the desk. Check the employer name and the "
        "24-month validity before you leave the counter."
    )
    pdf.ln(3)

    pdf.head("CARRY ON YOUR PERSON")
    pdf.para(
        "Passport with visa counterfoil; approval letter; this sheet; PDOS "
        "certificate; signed contract; offer letter; receipt; a pen."
    )
    pdf.ln(3)

    pdf.head("SETTLEMENT FUNDS - RETURN")
    pdf.para(
        f"The government portion of stage 2, PHP {GOVERNMENT_LOCAL:,}, is returned to "
        "you after the permit is issued at the port of entry. Give this sheet to "
        f"{PICKUP_NAME} and the refund is released the same week. The handling "
        f"charge (PHP {BALANCE_LOCAL - GOVERNMENT_LOCAL:,}) is retained."
    )
    pdf.ln(3)

    pdf.head("FIRST SEVEN DAYS")
    pdf.para(
        "SIN application at Service Canada; bank account; Alberta health card "
        "registration; first shift on the start date below. The settlement officer "
        "accompanies you to the first two."
    )
    pdf.kv("Start date", date.fromisoformat(v["start_date"]).strftime("%d %B %Y"))
    pdf.sign_block("Maria Reyes", "HR Coordinator")
    pdf.output(d / "4_arrival_sheet.pdf")


class LmiaDoc(Doc):
    """ESDC/Service Canada decision letter and its annexes."""

    def __init__(self, v: dict):
        super().__init__("LMIA Decision Letter")
        self.v = v
        self.ref = v["lmia"]
        self.set_auto_page_break(False)

    def header(self):
        self.image(str(FLAG), x=self.l_margin, y=13, w=8)
        lines = ("Government", "of Canada", "Gouvernement", "du Canada")
        for i, line in enumerate(lines):
            self.set_xy(self.l_margin + 11, 11 + i * 4.2)
            self.set_font(FAMILY, "B" if i < 2 else "", 9)
            self.cell(0, 4.2, line)
        self.set_xy(self.l_margin, 13)
        self.set_font(FAMILY, "B", 8.5)
        self.cell(self.w - self.l_margin - self.r_margin, 5,
                  f"LMIA # {self.ref}", align="R")
        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.9)
        self.line(self.l_margin, 33, self.w - self.r_margin, 33)
        self.set_line_width(0.2)
        self.set_y(38)
        self.set_font(FAMILY, "", 10)

    def footer(self):
        self.set_y(-20)
        base = self.get_y()
        self.set_draw_color(120, 120, 120)
        self.set_line_width(1.5)
        self.line(self.l_margin, base, self.w - self.r_margin, base)
        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.4)
        self.line(self.l_margin, base + 1.3, self.w - self.r_margin, base + 1.3)
        self.set_line_width(0.2)

        y = base + 3
        self.set_xy(self.l_margin, y)
        self.set_font(FAMILY, "", 7.5)
        self.cell(60, 5, f"{LMIA_ISSUED:%d-%m-%Y} 12:01 PM")
        self.set_xy(self.l_margin, y)
        self.cell(self.w - self.l_margin - self.r_margin, 5,
                  f"Page {self.page_no()}", align="C")
        self.set_xy(self.w - self.r_margin - 24, y - 4.5)
        self.set_font("Times", "", 17)
        self.cell(24, 8, "Canada", align="R")
        self.image(str(FLAG), x=self.w - self.r_margin - 9.5, y=y - 7, w=5)
        self.set_font(FAMILY, "", 10)

    def bullet(self, text: str):
        self.set_x(self.l_margin + 5)
        self.set_font(FAMILY, "", 10)
        self.multi_cell(self.w - self.l_margin - self.r_margin - 5, 5.5, "\u2022  " + text,
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.5)

    def clause(self, letter: str, text: str):
        self.set_x(self.l_margin + 2)
        self.multi_cell(self.w - self.l_margin - self.r_margin - 2, 5.5, f"{letter}) {text}",
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.5)

    def row(self, label: str, value: str):
        self.set_x(self.l_margin + 8)
        self.set_font(FAMILY, "", 9)
        self.cell(52, 5.5, label)
        self.multi_cell(self.w - self.l_margin - self.r_margin - 60, 5.5, value,
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1)


def create_lmia(v: dict, apps: list[dict]) -> None:
    """Office copy. Four pages, matching the ESDC decision set."""
    d = out_dir(v) / "office"
    d.mkdir(parents=True, exist_ok=True)
    live = roster(apps)
    pos = next((i + 1 for i, x in enumerate(live) if x is v), 1)

    pdf = LmiaDoc(v)
    pdf.add_page()

    # --- page 1
    pdf.set_font(FAMILY, "", 9)
    pdf.cell(0, 5, f"CRA Business Number: {CRA_BN}", align="R",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(7)
    pdf.set_font(FAMILY, "", 10)
    pdf.cell(0, 5, f"{LMIA_ISSUED:%B %d, %Y}".upper(),
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(7)
    for line in (EMPLOYER.upper(),) + EMPLOYER_ADDR_LINES:
        pdf.cell(0, 5, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)
    pdf.cell(0, 5, f"{CONTACT_NAME},", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    pdf.write(5.5, "This is to inform you that Employment and Social Development Canada "
                   "(ESDC) /Service Canada (SC) has completed the processing of your Labour "
                   "Market Impact Assessment (LMIA) Application received on "
                   f"{LMIA_RECEIVED} for Caregiver at {EMPLOYER_ADDR_ONE}")
    pdf.ln(6)

    pdf.write(5.5, "It has been determined that hiring foreign nationals in the specified "
                   "occupation and at the specified work location is likely to have a "
                   "positive or neutral impact on the Canadian labour market. ")
    pdf.set_font(FAMILY, "B", 10)
    pdf.write(5.5, f"This positive LMIA expires on {LMIA_EXPIRY:%B %d, %Y}")
    pdf.set_font(FAMILY, "", 10)
    pdf.write(5.5, "; prior to this date, the foreign national(s) must submit their work "
                   "permit or permanent residency application(s) to Immigration, Refugees "
                   "and Citizenship Canada (IRCC).")
    pdf.ln(6)

    pdf.write(5.5, "This positive LMIA is based on the information and supporting "
                   "documentation you provided in your application. It is subject to your "
                   "compliance with legal requirements related to the employment of the "
                   "foreign Worker. Employers are responsible for:")
    pdf.ln(7)

    pdf.bullet("Ensuring they comply with all of the conditions and requirements of the "
               "Immigration and Refugee protection Act (IRPA), the Immigration and Refugee "
               "Protection Regulations (IRPR), and the temporary Foreign Worker (TFW) "
               "Program, as outlined in documents such as the LMIA application, the LMIA "
               "decision letter and annexes;")
    pdf.bullet("Keeping all records associated to their LMIA application and any other "
               "documents that demonstrate their compliance with the program conditions "
               "that are set out in the LMIA decision letter and annexes for a period of "
               "six years; and")
    pdf.bullet("Informing ESDC/SC of any changes or errors relating to an approved LMIA or "
               "the temporary foreign worker.")

    pdf.ln(1)
    pdf.write(5.5, "TO view the Program Requirements, you agreed to comply with as part of "
                   "your application submission, please visit:")
    pdf.ln(6)
    pdf.write(5.5, "https://www.canada.ca/en/employment-social-development/services/"
                   "foreign-workers.html")
    pdf.ln(7)

    pdf.write(5.5, "This LMIA may be revoked or suspended if")
    pdf.ln(6)
    pdf.clause("a", "New information becomes known after the time the LMIA is issued that, "
                    "if known before, would have led to a different result or indicates that "
                    "the employment of the foreign worker under the work permit is having, "
                    "or will have, a significant negative effect on the labour market in "
                    "Canada,")
    pdf.clause("b", "you, your third-party, or the group of employers of which you are part "
                    "of provided false, misleading or inaccurate information in the context "
                    "of the request for the LMIA;")
    pdf.clause("c", "your name has been added to the list referred to in subsection "
                    "209.91(3) of the IRPR")
    pdf.clause("d", "There are reasonable grounds to suspect that you are not complying "
                    "with the conditions set out in IRPR")

    # --- page 2
    pdf.add_page()
    pdf.para("If you decide to cancel your offer of employment or that you no longer need "
             "to hire a foreign national before their entry to Canada, you must "
             "immediately contact the affected foreign national(s) and notify Service "
             "Canada by contacting the Employer Contact Center at or by dialing if the "
             "employment location is within the province of Quebec. Failure to do so could "
             "impact the outcome of future LMIA applications.")
    pdf.ln(3)
    pdf.head("WORK PERMIT OR PERMANENT RESIDENCY APPLICATION")
    pdf.para("Employers must provide copies of this LMIA Letter and the annexed Employment "
             "Details page to the foreign nationals in order for them to apply for a work "
             "permit or permanent residency. To obtain more information, please visit "
             "Immigration, Refugees and Citizenship Canada (IRCC) at "
             "https://www.canada.ca/en/immigration-refugees-citizenship/services/"
             "work-canada.html")
    pdf.ln(3)
    pdf.head("FOREIGN WORKERRIGHTS")
    pdf.para("To obtain information on the rights of people temporarily working in Canada, "
             "see Understand Your Rights Foreign Workers at "
             "https://www.canada.ca/en/immigration-refugees-citizenship/services/"
             "work-canada.html")
    pdf.ln(3)
    pdf.head("REPORTING ABUSE OR MISUSE")
    pdf.para('To report abuse or misuse of the Temporary Foreign Worker Program, see the '
             '"Online Fraud Reporting Tool at www.servicecanada.gc.ca or call the Service '
             "Canada Confidential Tip Line at 1-866-602-9448. Callers can choose to remain "
             "anonymous.")
    pdf.ln(3)
    pdf.para("NOTE: inspections with or without prior notice can be conducted anytime "
             "within a six-year period beginning on the first day of employment of the "
             "foreign worker.")
    pdf.ln(3)
    pdf.para("If you have any questions or concerns regarding this letter, please refer to "
             "the contact information provided below")
    pdf.ln(6)
    pdf.para("Sincerely")
    pdf.ln(14)
    pdf.set_font(FAMILY, "", 9)
    for line in ("Payment Service Officer", EMPLOYER.upper()) + EMPLOYER_ADDR_LINES:
        pdf.cell(0, 5, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # --- page 3
    pdf.add_page()
    pdf.h1("EMPLOYMENT DETAILS", 10)
    pdf.ln(2)
    pdf.row("LMIA Stream:", "Low-Wage")
    pdf.row("LMIA Validity Period:", LMIA_VALIDITY)
    pdf.ln(1)
    pdf.set_font(FAMILY, "", 9)
    pdf.multi_cell(0, 5.5, "*Please take note that the foreign worker(s) must apply to IRCC "
                          "for a work permit or permanent visa prior to this date.",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    pdf.head("EMPLOYER INFORMATION")
    pdf.row("CRA Business Number:", CRA_BN)
    pdf.row("Legal Business Name:", EMPLOYER.upper())
    pdf.row("Employer Business Address:", EMPLOYER_ADDR_ONE)
    pdf.ln(4)

    pdf.head("EMPLOYER CONTACT(S)")
    pdf.row("Contact Name:", CONTACT_NAME)
    pdf.row("Contact Phone Number:", CONTACT_TEL)
    pdf.row("Other Phone Number:", "N/A")
    pdf.row("Title:", CONTACT_TITLE)
    pdf.ln(4)

    pdf.head("JOB INFORMATION")
    pdf.row("NOC Code and Title:", "44101 - HOME SUPPORT WORKERS, CAREGIVERS AND RELATED "
                                   "OCCUPATIONS")
    pdf.row("Number of Positions:", str(LMIA_POSITIONS))
    pdf.row("Education Requirements:", "Secondary school graduation")
    pdf.row("Language Requirements:", "Verbal: English\nWritten: English")
    pdf.row("Duration of employment:", "2 Year(s)")
    pdf.row("Wage:", "$ 25.00/ Hourly CAD")
    pdf.ln(4)

    pdf.head("LOCATION OF EMPLOYMENT")
    pdf.ln(2)
    pdf.set_x(pdf.l_margin + 8)
    pdf.set_font(FAMILY, "", 9)
    pdf.multi_cell(0, 5.5, EMPLOYER_ADDR_ONE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # --- page 4
    pdf.add_page()
    pdf.h1("FOREIGN WORKER", 10)
    pdf.ln(2)
    pdf.set_draw_color(90, 90, 90)
    pdf.set_font(FAMILY, "", 8.5)
    pdf.multi_cell(0, 5, "Do not forward the FOREIGN WORKER NAMES document to the foreign "
                         "worker(s). This document is intended for employer records only "
                         "and is not required for the purposes of applying for a work "
                         "permit or a permanent resident status. The foreign worker only "
                         "requires the LMIA Confirmation letter and Employment Details "
                         "document identifying the LMIA number",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT, border=1)
    pdf.ln(4)

    pdf.set_font(FAMILY, "B", 9)
    pdf.cell(0, 6, "NAMES", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(6)
    pdf.head("FOREIGN WORKER(S) INFORMATION")
    pdf.ln(2)

    parts = v["name"].split()
    last = parts[-1].upper()
    first = " ".join(parts[:-1]).upper() or last
    pdf.row("Last Name:", last)
    pdf.row("First Name:", first)
    pdf.ln(4)

    pdf.set_font(FAMILY, "", 9)
    pdf.cell(0, 5, f"As of {date.today():%Y-%m-%d} ({pos:02d}) of ({LMIA_POSITIONS}) "
                   "positions filed", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.output(d / "0_lmia.pdf")


# ---------------------------------------------------------------- stage gating

STAGE_KEYS = {
    1: "offer_date",
    2: "receipt_date",
    3: "preapproval_date",
    4: "approval_date",
}

DOC_PLAN = {
    1: ["1_job_offer.pdf"],
    2: ["1_job_offer.pdf", "2_receipt.pdf"],
    3: ["1_job_offer.pdf", "2_receipt.pdf", "3_preapproval.pdf"],
    4: ["1_job_offer.pdf", "2_receipt.pdf", "3_preapproval.pdf",
        "4_approval.pdf", "4_itinerary.pdf", "4_arrival_sheet.pdf"],
}

STAGE_TITLE = {
    1: "Offer issued",
    2: "Stage 1 settled",
    3: "Eligibility confirmed",
    4: "Approved - flight frozen",
}


def freeze_flight(v: dict) -> None:
    """Called once, on the way into stage 4. Never recomputed afterwards."""
    if v.get("flight_date"):
        return
    base = date.fromisoformat(v["approval_date"])
    v["flight_date"] = (base + timedelta(days=FLIGHT_LEAD)).isoformat()
    v["start_date"] = (base + timedelta(days=START_LEAD)).isoformat()


def start_text(v: dict) -> str:
    d = date.fromisoformat(v["start_date"]).strftime("%d %B %Y")
    return f"{d} (confirmed)" if int(v.get("stage", 1)) >= STATUS_STAGE else f"on or about {d}"


def prune(v: dict) -> bool:
    """Documents above the current stage are removed, not just unlinked."""
    allowed = set(DOC_PLAN[int(v.get("stage", 1))]) | {"0_lmia.pdf"}
    gone = False
    for p in out_dir(v).rglob("*.pdf"):
        if p.name not in allowed:
            p.unlink()
            gone = True
    return gone


def bump(v: dict) -> None:
    v["revision"] = int(v.get("revision", 1)) + 1


def build(v: dict, apps: list[dict]) -> bool:
    """Render every document the record has earned. True if the record changed."""
    ensure_assets()
    dirty = False

    # Records written under an older stage model are normalised, not trusted.
    if v.get("stage_v") != STAGE_MODEL:
        v["stage_v"] = STAGE_MODEL
        dirty = True

    raw = int(v.get("stage", 1))
    stage = max(1, min(4, raw))
    if stage != raw:
        v["stage"] = stage
        dirty = True

    # A date is stamped the first time a stage is reached and then never moves.
    for s in range(1, stage + 1):
        key = STAGE_KEYS[s]
        if not v.get(key):
            v[key] = date.today().isoformat()
            bump(v)
            dirty = True

    if stage >= STATUS_STAGE:
        if not v.get("flight_date"):
            freeze_flight(v)
            dirty = True
    elif not v.get("start_date"):
        v["start_date"] = (date.fromisoformat(v["offer_date"]) + timedelta(days=45)).isoformat()
        dirty = True

    if stage >= 1:
        create_lmia(v, apps)
    if stage >= 1:
        create_job_offer(v, date.fromisoformat(v["offer_date"]), start_text(v))
    if stage >= 2:
        create_receipt(v, date.fromisoformat(v["receipt_date"]))
    if stage >= 3:
        create_preapproval(v, date.fromisoformat(v["preapproval_date"]))
    if stage >= 4:
        create_approval(v, date.fromisoformat(v["approval_date"]))
        create_itinerary(v, date.fromisoformat(v["approval_date"]))
        create_arrival_sheet(v, date.fromisoformat(v["approval_date"]))

    dirty |= prune(v)
    write_page(v)
    return dirty


# ---------------------------------------------------------------- html

CSS = """
:root{--navy:#12244a;--ink:#181e30;--muted:#4b5b7a;--line:#d8dde8;--red:#d80a1a;--green:#0e6e3c}
*{box-sizing:border-box}
body{margin:0;font:16px/1.55 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:#f4f6fa}
header{background:var(--navy);color:#fff;padding:22px 20px}
header .in{max-width:860px;margin:0 auto;display:flex;justify-content:space-between;align-items:center;gap:16px}
header a{color:#cfe0ff;text-decoration:none;font-size:14px}
main{max-width:860px;margin:0 auto;padding:26px 20px 60px}
h1{font-size:24px;margin:0 0 4px}
h2{font-size:15px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:30px 0 10px}
.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin:0 0 16px}
.badge{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.08em;padding:4px 10px;border-radius:99px;border:1px solid currentColor}
.ok{color:var(--green)}.wait{color:var(--muted)}
dl{display:grid;grid-template-columns:180px 1fr;gap:8px 16px;margin:0;font-size:15px}
dt{color:var(--muted)}
dd{margin:0}
ol.docs{list-style:none;margin:0;padding:0}
ol.docs li{padding:11px 0;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:12px}
ol.docs li:last-child{border:0}
ol.docs a{color:var(--navy);font-weight:600;text-decoration:none;border-bottom:2px solid #cfe0ff}
table{width:100%;border-collapse:collapse;font-size:15px;background:#fff}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line)}
th{font-size:12px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}
tr.open td{color:#9aa6bd}
td.n{width:52px;color:var(--muted);font-variant-numeric:tabular-nums}
footer{max-width:860px;margin:0 auto;padding:0 20px 50px;font-size:13px;color:var(--muted)}
#gate,#ogate{max-width:360px;margin:70px auto;background:#fff;border:1px solid var(--line);border-radius:10px;padding:26px}
#ogate{margin:0;padding:0;border:0;max-width:none}
#gate input,#ogate input{width:100%;padding:10px;border:1px solid var(--line);border-radius:6px;font-size:15px;margin:10px 0}
#gate button,#ogate button{width:100%;padding:10px;border:0;border-radius:6px;background:var(--navy);color:#fff;font-size:15px;cursor:pointer}
#err,#oerr{color:var(--red);font-size:14px;min-height:20px}

/* --- modern profile layer, appended so the base rules above stay intact --- */
:root{--line2:#e3e8f1;--shadow:0 1px 2px rgba(18,36,74,.05),0 10px 28px -16px rgba(18,36,74,.28);--r2:14px}
header{background:linear-gradient(135deg,#12244a,#1c3563);position:sticky;top:0;z-index:20;box-shadow:0 2px 14px rgba(18,36,74,.22);padding:18px 20px}
header strong{font-size:15px;letter-spacing:.01em}
header a{font-size:13px;font-weight:600;border-bottom:1px solid rgba(207,224,255,.35);padding-bottom:1px}
header a:hover{color:#fff;border-color:#fff}
main{max-width:1000px;padding:28px 20px 70px}
h1{font-size:29px;line-height:1.15;margin:0 0 6px;letter-spacing:-.02em}
h2{font-size:12px;letter-spacing:.11em;margin:26px 0 10px;font-weight:700}
h2:first-child{margin-top:0}
.card{border:1px solid var(--line2);border-radius:var(--r2);padding:20px 22px;box-shadow:var(--shadow);position:relative;transition:box-shadow .18s}
.card:hover{box-shadow:0 2px 4px rgba(18,36,74,.06),0 16px 36px -18px rgba(18,36,74,.32)}
.sub{color:var(--muted);margin:0 0 2px;font-size:14.5px}
.hint{color:var(--muted);font-size:13.5px}
dl{grid-template-columns:132px 1fr;gap:9px 14px}
dt{font-size:13.5px;padding-top:1px}
dd{font-weight:500;word-break:break-word}
dd.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:14px}
ol.docs li{align-items:center;font-size:15px}
ol.docs a{transition:border-color .15s}
ol.docs a:hover{border-color:var(--navy)}
.pill{display:inline-block;font-size:11.5px;font-weight:700;letter-spacing:.07em;padding:3px 9px;border-radius:99px;border:1px solid currentColor;text-transform:uppercase;vertical-align:2px}
.pill.ok{color:var(--green);background:#eefaf3}
.pill.wait{color:var(--muted);background:#f2f4f9}
.tag{font-size:11px;font-weight:700;color:var(--muted);letter-spacing:.08em;background:#f2f4f9;border-radius:6px;padding:2px 7px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:0 18px;align-items:start}
.cols>div{min-width:0}
button{font:inherit;cursor:pointer;border-radius:10px;border:1px solid var(--line2);background:#fff;color:var(--ink);padding:9px 14px;font-size:14px;font-weight:600;transition:background .15s,border-color .15s,transform .05s}
button:hover{background:#f7f9fd;border-color:#c9d3e6}
button:active{transform:translateY(1px)}
button:disabled{opacity:.55;cursor:default}
.ghost{font-size:12.5px;padding:5px 10px;color:var(--muted);font-weight:600;position:absolute;top:14px;right:14px}
.ghost:hover{color:var(--navy)}
.danger{background:var(--red);border-color:var(--red);color:#fff}
.danger:hover{background:#a90d27;border-color:#a90d27}
.actbar{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0 4px}
#gate{max-width:370px;margin:76px auto;border-radius:var(--r2);box-shadow:var(--shadow)}
#gate input{padding:11px 12px;border-radius:9px;background:#fbfcfe}
#gate input:focus,#ogate input:focus{outline:2px solid #b9cdf5;outline-offset:1px;border-color:#b9cdf5}
#gate button{padding:11px}
tr.gone td{opacity:.5}
tr.gone a{text-decoration:line-through}
th{background:#fafbfe;font-size:11.5px;letter-spacing:.08em}
tr:last-child td{border-bottom:0}
.veil{position:fixed;inset:0;background:rgba(18,36,74,.55);backdrop-filter:blur(2px);display:flex;align-items:center;justify-content:center;padding:20px;z-index:50}
.box{background:#fff;border-radius:18px;max-width:470px;width:100%;padding:26px;box-shadow:0 24px 60px -20px rgba(0,0,0,.5)}
.box h3{margin:0 0 10px;font-size:19px;letter-spacing:-.01em}
.box p{margin:0 0 10px;font-size:14.5px}
.box code{display:block;background:#f2f4f9;border:1px solid var(--line2);border-radius:9px;padding:11px 12px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px;margin:6px 0 18px;word-break:break-all;user-select:all}
.box .row{display:flex;gap:10px;justify-content:flex-end}
.note{background:#fff6e6;border:1px solid #f0d9a8;border-radius:10px;padding:11px 14px;font-size:14px;margin:0 0 16px}
@media(max-width:760px){
  .cols{grid-template-columns:1fr}
  dl{grid-template-columns:118px 1fr}
  h1{font-size:25px}
}
"""

GATE_JS = """
const gate=document.getElementById('gate'), body=document.getElementById('body');
const stored=gate.dataset.hash, form=document.getElementById('f');
const input=document.getElementById('p'), err=document.getElementById('err');
async function sha(s){
  const b=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
}
function open(){gate.hidden=true;body.hidden=false;}
form.addEventListener('submit',async e=>{
  e.preventDefault();
  if(await sha(input.value.trim().toLowerCase())===stored){
    sessionStorage.setItem('g','1');open();
  } else {err.textContent='Wrong password.';input.select();}
});
if(sessionStorage.getItem('g')==='1')open();
"""

OFFICE_JS = """
const og=document.getElementById('ogate'), ob=document.getElementById('obody');
const oh=og.dataset.hash, of=document.getElementById('of');
const op=document.getElementById('op'), oe=document.getElementById('oerr');
of.addEventListener('submit',async e=>{
  e.preventDefault();
  if(await sha(op.value.trim().toLowerCase())===oh){
    og.hidden=true;ob.hidden=false;sessionStorage.setItem('og','1');
  } else {oe.textContent='Wrong office password.';op.select();}
});
if(sessionStorage.getItem('og')==='1'){og.hidden=true;ob.hidden=false;}
"""

COPY_JS = """
async function copyText(t){
  try{await navigator.clipboard.writeText(t);return true;}
  catch(e){
    const ta=document.createElement('textarea');
    ta.value=t;ta.style.position='fixed';ta.style.opacity='0';
    document.body.appendChild(ta);ta.select();
    try{document.execCommand('copy');}catch(_){}
    ta.remove();return true;
  }
}
document.querySelectorAll('[data-copy]').forEach(b=>{
  b.addEventListener('click',async()=>{
    const src=document.querySelector(b.dataset.copy);
    if(!src) return;
    await copyText(src.innerText.trim());
    const old=b.textContent;
    b.textContent='Copied';
    setTimeout(()=>{b.textContent=old;},1200);
  });
});
"""

CANCEL_JS = """
const CANCEL_KEY='gci_cancelled';
const cbtn=document.getElementById('cancel-btn');
const modal=document.getElementById('modal');
const note=document.getElementById('cancelled-note');

function already(){
  const list=JSON.parse(localStorage.getItem(CANCEL_KEY)||'[]');
  return list.includes(cbtn.dataset.token);
}
function markDone(){
  cbtn.disabled=true;
  cbtn.textContent='Cancelled';
  note.hidden=false;
}
function show(){
  if(already()){markDone();return;}
  modal.hidden=false;
  document.getElementById('modal-yes').focus();
}
function hide(){modal.hidden=true;}

cbtn.addEventListener('click',show);
document.getElementById('modal-no').addEventListener('click',hide);
document.getElementById('modal-yes').addEventListener('click',async()=>{
  const list=JSON.parse(localStorage.getItem(CANCEL_KEY)||'[]');
  if(!list.includes(cbtn.dataset.token)) list.push(cbtn.dataset.token);
  localStorage.setItem(CANCEL_KEY,JSON.stringify(list));
  await copyText(cbtn.dataset.cmd);
  hide();markDone();
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!modal.hidden)hide();});
modal.addEventListener('click',e=>{if(e.target===modal)hide();});
if(already())markDone();
"""

ROSTER_JS = """
const gone=JSON.parse(localStorage.getItem('gci_cancelled')||'[]');
if(gone.length){
  document.querySelectorAll('tr[data-token]').forEach(tr=>{
    if(gone.includes(tr.dataset.token)) tr.classList.add('gone');
  });
}
"""


def shell(title: str, inner: str, *, roster_href: str | None = None,
          script: str = "") -> str:
    nav = f"<a href='{escape(roster_href)}'>Roster</a>" if roster_href else ""
    return (
        "<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{CSS}</style>"
        "<header><div class=in>"
        f"<strong>{escape(AGENCY)}</strong>"
        f"{nav}"
        f"</div></header>{inner}"
        + (f"<script>{script}</script>" if script else "")
        + "</html>"
    )


def _ver(v: dict, key: str) -> str:
    ok = bool(v.get(key, True))
    return ("<span class='pill ok'>Verified</span>" if ok
            else "<span class='pill wait'>Pending</span>")


def write_page(v: dict) -> None:
    stage = int(v.get("stage", 1))
    approved = stage >= STATUS_STAGE
    label = "APPROVED" if approved else "QUALIFIED"
    css_class = "ok" if approved else "wait"

    released = "".join(
        f"<li><a href='{escape(name)}'>{escape(name[2:-4].replace('_', ' ').title())}</a>"
        f"<span class=tag>{escape(name[0])}</span></li>"
        for name in DOC_PLAN[stage]
    )
    locked = "".join(
        f"<li>{escape(name[2:-4].replace('_', ' ').title())}"
        f"<span class='tag wait'>locked</span></li>"
        for s in range(stage + 1, 5) for name in DOC_PLAN[s]
    )
    timeline = "".join(
        f"<li>{escape(STAGE_TITLE[s])}<span class=tag>{escape(v.get(STAGE_KEYS[s]) or '-')}</span></li>"
        for s in range(1, 5)
    )
    flight = (
        f"<li>Flight<span class=tag>{escape(v['flight_date'])} - frozen</span></li>"
        if v.get("flight_date")
        else "<li>Flight<span class='tag wait'>not yet booked</span></li>"
    )
    cmd = f'python generate.py --cancel "{v["name"]}"'

    # Two equal halves so either side can be copied on its own.
    left = (
        "<div>"
        "<h2>File</h2>"
        "<div class=card id=file>"
        "<button class=ghost data-copy='#file'>Copy details</button>"
        "<dl>"
        f"<dt>Passport</dt><dd class=mono>{escape(v['passport'])} "
        f"{_ver(v, 'passport_verified')}</dd>"
        f"<dt>Birth certificate</dt><dd>{_ver(v, 'birth_cert_verified')}</dd>"
        f"<dt>Date of birth</dt><dd>{escape(v['dob'])}</dd>"
        f"<dt>Address</dt><dd>{escape(v['address'])}</dd>"
        f"<dt>City</dt><dd>{escape(v['city'])}</dd>"
        f"<dt>LMIA No.</dt><dd class=mono>{escape(v['lmia'])}</dd>"
        f"<dt>File No.</dt><dd class=mono>{escape(v['file_no'])}</dd>"
        f"<dt>Start date</dt><dd>{escape(start_text(v))}</dd>"
        "</dl></div>"
        "<h2>Fees</h2><div class=card><dl>"
        "<dt>Placement fee</dt><dd>Employer's - not charged to the worker</dd>"
        f"<dt>Stage 1</dt><dd>PHP {STAGE1_LOCAL:,} - settled</dd>"
        f"<dt>Stage 2</dt><dd>PHP {SETTLEMENT_LOCAL:,} - PHP {GOVERNMENT_LOCAL:,} held "
        f"and returned on arrival, PHP {BALANCE_LOCAL - GOVERNMENT_LOCAL:,} handling "
        "retained</dd>"
        "</dl></div>"
        "</div>"
    )

    right = (
        "<div>"
        "<h2>Documents released</h2>"
        "<div class=card id=doclist>"
        "<button class=ghost data-copy='#doclist'>Copy list</button>"
        f"<ol class=docs>{released}{locked}</ol></div>"
        "<h2>Progress</h2><div class=card><ol class=docs>"
        f"{timeline}{flight}</ol></div>"
        "<h2>Office copy</h2><div class=card id=office>"
        f"<div id=ogate data-hash='{hashlib.sha256(v['office_password'].encode()).hexdigest()}'>"
        "<p class=hint style='margin:0 0 4px'>Employer records. Office password only - "
        "not the password above.</p>"
        "<form id=of><input id=op type=password autocomplete=off placeholder='Office "
        "password'><div id=oerr></div><button>Unlock</button></form></div>"
        "<div id=obody hidden><ol class=docs><li>"
        "<a href='office/0_lmia.pdf'>LMIA decision letter and annexes (4 pages)</a>"
        "<span class=tag>office</span></li></ol></div></div>"
        "</div>"
    )

    inner = (
        "<main id=body hidden>"
        f"<h1>{escape(v['name'])}</h1>"
        f"<p><span class='badge {css_class}'>{label}</span></p>"
        f"<p class=sub>Ref {escape(v['app_ref'])} &middot; {escape(EMPLOYER)}</p>"
        "<div class=note id=cancelled-note hidden>Cancelled. Paste the copied command "
        "into the terminal and run it to drop this name from the JSON and the roster "
        "PDF.</div>"
        "<div class=actbar>"
        f"<button id=cancel-btn data-token='{escape(v['token'])}' "
        f"data-cmd='{escape(cmd)}'>Cancel application</button>"
        "</div>"
        f"<div class=cols>{left}{right}</div>"
        "<p class=sub style='font-size:13.5px;margin-top:18px'>Documents above the current "
        "stage are removed on rebuild, so a guessable filename shows nothing early.</p>"
        "<div id=modal class=veil hidden>"
        "<div class=box role=dialog aria-modal=true aria-labelledby=mtitle>"
        "<h3 id=mtitle>Cancel this application?</h3>"
        f"<p>This removes <strong>{escape(v['name'])}</strong> from "
        "<code style='display:inline;padding:1px 5px'>applicants.json</code> and from the "
        "roster PDF, and deletes their document folder. The page goes with it. It cannot "
        "be undone.</p>"
        "<p class=hint>On confirm the command below is copied. Paste it in the terminal "
        "and run it to apply.</p>"
        f"<code id=cmd>{escape(cmd)}</code>"
        "<div class=row><button id=modal-no class=ghost style='position:static'>Keep</button>"
        "<button id=modal-yes class=danger>Cancel application</button></div>"
        "</div></div>"
        "</main>"
    )

    office = ""

    gate = (
        f"<div id=gate data-hash='{hashlib.sha256(v['password'].encode()).hexdigest()}'>"
        f"<strong>{escape(AGENCY)}</strong>"
        f"<p class=hint style='font-size:14px'>File {escape(v['app_ref'])}. "
        "Enter the password sent by the office.</p>"
        "<form id=f><input id=p type=password autocomplete=off placeholder=Password>"
        "<div id=err></div><button>Open file</button></form></div>"
    )

    html = shell(f"{v['name']} - {v['app_ref']}", gate + inner + office,
                 roster_href="../applicants.html",
                 script=GATE_JS + OFFICE_JS + COPY_JS + CANCEL_JS)
    (out_dir(v) / "index.html").write_text(html, encoding="utf-8")


def write_home(apps: list[dict]) -> None:
    inner = (
        "<main><h1>Global Caregivers Inc.</h1>"
        f"<p class=sub>Licence {escape(LICENSE)} &middot; "
        f"valid to {LICENSE_VALID_UNTIL:%d %B %Y}</p>"
        f"<div class=card><p style='margin:0'>Roster of applicants for "
        f"{escape(EMPLOYER)}, Edmonton, Alberta. The placement fee is the employer's."
        "</p></div>"
        "<p class=sub style='font-size:13.5px'>The roster is office-only and is not "
        "linked here. Open <code>applicants.html</code> directly and enter the office "
        "password.</p></main>"
    )
    HOME_PAGE.write_text(shell("Global Caregivers Inc.", inner), encoding="utf-8")


def write_applicants(apps: list[dict], admin: str) -> None:
    live = roster(apps)
    rows = []
    for i in range(SLOTS_TOTAL):
        if i < len(live):
            v = live[i]
            rows.append(
                f"<tr data-token='{escape(v['token'])}'><td class=n>{i + 1}</td>"
                f"<td><a href='{escape(folder(v))}/index.html'>{escape(v['name'])}</a></td>"
                f"<td>{v['age']}</td><td>{escape(v['city'])}</td></tr>"
            )
        else:
            rows.append(f"<tr class=open><td class=n>{i + 1}</td>"
                        "<td>open place</td><td>-</td><td>-</td></tr>")

    gate = (
        f"<div id=gate data-hash='{hashlib.sha256(admin.encode()).hexdigest()}'>"
        "<strong>Office access</strong>"
        "<p class=hint style='font-size:14px'>The roster is office-only. Enter the "
        "password from admin.txt.</p>"
        "<form id=f><input id=p type=password autocomplete=off placeholder=Password>"
        "<div id=err></div><button>Open roster</button></form></div>"
    )

    inner = (
        "<main id=body hidden><h1>Applicant roster</h1>"
        f"<p class=sub>{date.today():%d %B %Y} &middot; {len(live)} of "
        f"{ROSTER_MAX} places filled &middot; {SLOTS_TOTAL} slots. Newest at the tail; "
        "the earliest falls off when the block is full.</p>"
        "<p class=sub style='font-size:14px'><a href='roster.pdf' "
        "style='color:#12244a;font-weight:600'>Download the roster as PDF</a></p>"
        "<div class=card style='padding:0;overflow:hidden'><table>"
        "<tr><th>No.</th><th>Name</th><th>Age</th><th>City</th></tr>"
        + "".join(rows) + "</table></div>"
        "<p class=sub style='font-size:13.5px'>Number, name, age and city only. Each "
        "file opens behind the password sent to that applicant. Rows struck through "
        "were cancelled in a browser and are awaiting the build.</p></main>"
    )

    ROSTER_PAGE.write_text(
        shell("Applicant roster", gate + inner, script=GATE_JS + ROSTER_JS),
        encoding="utf-8",
    )


def create_roster(apps: list[dict]) -> None:
    live = roster(apps)
    pdf = Doc("Applicant Roster")
    pdf.ref = "ROSTER-2026"
    pdf.add_page()
    pdf.h1("APPLICANT ROSTER", 14)
    pdf.sub(f"{date.today():%d %B %Y}  |  {len(live)} of {ROSTER_MAX} places filled  |  "
            f"{SLOTS_TOTAL} slots")
    pdf.ln(2)

    # 10 + 72 + 14 + 40 + 26 = 162mm inside a 170mm text column.
    cols = (10, 72, 14, 40, 26)
    pdf.set_font(FAMILY, "B", 8.5)
    for w, txt in zip(cols, ("NO.", "NAME", "AGE", "CITY", "STATUS")):
        pdf.cell(w, 7, txt)
    pdf.ln()
    pdf.set_font(FAMILY, "", 9)
    for i in range(SLOTS_TOTAL):
        if i < len(live):
            v = live[i]
            row = (str(i + 1), v["name"], str(v["age"]), v["city"], status(v))
        else:
            row = (str(i + 1), "-", "-", "-", "open")
        for w, txt in zip(cols, row):
            pdf.cell(w, 6, txt)
        pdf.ln()
    pdf.output(OUT_DIR / "roster.pdf")


# ---------------------------------------------------------------- data

def _identifiers(v: dict) -> bool:
    """Fill anything a record predates. Deterministic per field, never by draw order."""
    dirty = False
    if not v.get("token"):
        v["token"] = token()
        dirty = True
    if not v.get("password"):
        v["password"] = password()
        dirty = True
    if not v.get("office_password"):
        v["office_password"] = office_password()
        dirty = True
    if not v.get("app_ref"):
        rng = _seeded(v, "app_ref")
        v["app_ref"] = "GCI-26-" + "".join(rng.choice("0123456789") for _ in range(5))
        dirty = True
    if not v.get("lmia"):
        v["lmia"] = lmia_no(v)
        dirty = True
    if not v.get("receipt_no"):
        v["receipt_no"] = receipt_no(v)
        dirty = True
    if not v.get("file_no"):
        rng = _seeded(v, "file")
        v["file_no"] = "MAN-2026-" + "".join(rng.choice("0123456789") for _ in range(6))
        dirty = True
    if not v.get("passport"):
        v["passport"] = passport_no(v)
        dirty = True
    for key, default in (("stage", 1), ("archived", False), ("revision", 1),
                         ("passport_verified", True), ("birth_cert_verified", True)):
        if key not in v:
            v[key] = default
            dirty = True
    return dirty


def load_apps() -> tuple[list[dict], bool]:
    if not DATA.exists():
        return [], False
    apps = json.loads(DATA.read_text(encoding="utf-8"))
    dirty = False
    for v in apps:
        dirty |= _identifiers(v)
    return apps, dirty


def save_apps(apps: list[dict]) -> None:
    """Write beside the target and swap, so a crash cannot truncate the record."""
    tmp = DATA.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(apps, indent=2) + "\n", encoding="utf-8")
    tmp.replace(DATA)


def write_keys(apps: list[dict]) -> None:
    lines = ["# name\tfolder\tpage password\toffice password"]
    for v in sorted(apps, key=lambda a: a["name"].lower()):
        flag = "\tarchived" if v.get("archived") else ""
        lines.append(f"{v['name']}\t{folder(v)}\t{v['password']}\t{v['office_password']}{flag}")
    KEYS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add")
    ap.add_argument("--passport")
    ap.add_argument("--address")
    ap.add_argument("--city")
    ap.add_argument("--age")
    ap.add_argument("--dob")
    ap.add_argument("--password")
    ap.add_argument("--stage", nargs=2, metavar=("NAME", "N"))
    ap.add_argument("--archive")
    ap.add_argument("--unarchive")
    ap.add_argument("--cancel", metavar="NAME")
    ap.add_argument("--yes", action="store_true", help="skip the --cancel prompt")
    ap.add_argument("--show", action="store_true",
                    help="print the page passwords and exit")
    args = ap.parse_args()

    ensure_assets()
    OUT_DIR.mkdir(exist_ok=True)
    admin = get_admin()
    apps, dirty = load_apps()

    if args.show:
        if dirty:
            save_apps(apps)
        write_keys(apps)
        print(f"roster\t{ADMIN}\t{admin}")
        for v in apps:
            print(f"{v['name']:<28} {folder(v):<30} {v['password']}  "
                  f"office {v['office_password']}")
        return

    if date.today() > LICENSE_VALID_UNTIL:
        print(f"WARNING: licence {LICENSE} shows validity to "
              f"{LICENSE_VALID_UNTIL:%d %B %Y}, now passed.")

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

        # Lowercased here because the gate lowercases what is typed.
        pw = (args.password or password()).strip().lower()
        if len(pw) < 6:
            raise SystemExit("--password must be at least 6 characters")

        apps.append({
            "name": args.add.strip(),
            "passport": passport,
            "address": args.address.strip(),
            "city": args.city.strip(),
            "age": age,
            "dob": args.dob.strip(),
            "stage": 1,
            "stage_v": STAGE_MODEL,
            "revision": 1,
            "token": token(),
            "password": pw,
            "office_password": office_password(),
            "passport_verified": True,
            "birth_cert_verified": True,
        })
        save_apps(apps)
        apps, _ = load_apps()
        dirty = True

    def find(name: str) -> dict:
        for v in apps:
            if v["name"].lower() == name.strip().lower():
                return v
        raise SystemExit(f"no applicant named {name!r}")

    if args.stage:
        v = find(args.stage[0])
        want = int(args.stage[1])
        if not 1 <= want <= 4:
            raise SystemExit("--stage must be 1 to 4")
        if want != int(v.get("stage", 1)):
            v["stage"] = want
            bump(v)
            dirty = True
    if args.archive:
        find(args.archive)["archived"] = True
        dirty = True
    if args.unarchive:
        find(args.unarchive)["archived"] = False
        dirty = True
    if args.cancel:
        v = find(args.cancel)
        if not args.yes:
            ans = input(f"Remove {v['name']} from {DATA.name} and the roster PDF, and "
                        f"delete output/{folder(v)}/? [y/N] ")
            if ans.strip().lower() not in ("y", "yes"):
                raise SystemExit("nothing removed")
        apps.remove(v)
        shutil.rmtree(OUT_DIR / folder(v), ignore_errors=True)
        save_apps(apps)
        print(f"removed {v['name']}")

    try:
        for v in apps:
            dirty |= build(v, apps)
            print(f"{folder(v)}/  stage {v['stage']}  rev {v.get('revision', 1)}  "
                  f"pw {v['password']}  office {v['office_password']}")
    finally:
        if dirty:
            save_apps(apps)
        write_keys(apps)

    # Public surface: everything under output/, so output/ deploys on its own.
    # Stale copies from the old root-level layout are cleared first.
    for stale in (Path("index.html"), Path("applicants.html")):
        stale.unlink(missing_ok=True)

    write_home(apps)
    write_applicants(apps, admin)
    create_roster(apps)

    for page in (HOME_PAGE, ROSTER_PAGE, OUT_DIR / "roster.pdf"):
        if not page.exists() or page.stat().st_size == 0:
            raise SystemExit(f"build produced no {page}")

    print(f"roster: {len(roster(apps))} of {ROSTER_MAX} listed -> {ROSTER_PAGE}")
    print(f"roster password: {admin}  ({ADMIN})")
    print(f"passwords: {KEYS}")
    print("done")


if __name__ == "__main__":
    main()
