#!/usr/bin/env python3
"""Build the document set for each applicant in applicants.json.

Install locally: pip install fpdf2 pillow
Add an applicant locally:
  python generate.py --add "Rosa Lim" --passport P9921337C \
      --address "44 Burgos St., Bacolod City 6100" --city Bacolod \
      --age 29 --dob "08 June 1997"

Stages: 1 offer. 2 receipt. 3 pre-approval. 4 approval, itinerary and arrival
sheet, and the flight is frozen. Documents above the current stage are deleted
on rebuild, so a guessable filename can't leak a later stage.
Set "archived": true to drop someone off the roster while keeping their page.

The public roster is a fixed 46 numbered lines out of 50 slots, so the open
place is always visible. It lives on its own page (applicants.html); the home
page only links to it. Roster order is the file order, so an appended record is
always the next number: at 46 the first entry drops off, the rest move up one
place, and the newcomer lands on 46. The link list on the page is the same
window in the same order, and the PDF is that same window.

Each applicant's own page sits behind a password generated at intake and printed
to the console so the office can send it. The roster is public and shows nothing
but number, name, age and city.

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
import json
import math
import random
import re
import secrets
from base64 import b64encode
from datetime import date, datetime, timedelta
from html import escape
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
LICENSE_VALID_UNTIL = date(2026, 7, 24)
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

# The roster is a fixed block of lines inside a larger pool of slots. The file
# order is the intake order: an appended record is the next line, the earliest
# falls off once the block is full, and every remaining name moves up one
# place. The page list and the PDF are always the same window.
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


def folder(v: dict) -> str:
    return f"{slug(v['name'])}-{v['token']}"


def out_dir(v: dict) -> Path:
    d = OUT_DIR / folder(v)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _seeded(v: dict, *parts: str) -> random.Random:
    return random.Random("|".join([v["name"], *parts]))


def _num(v: dict, field: str, prefix: str, digits: int) -> str:
    rng = _seeded(v, field)
    return prefix + "".join(rng.choice("0123456789") for _ in range(digits))


def passport_no(v: dict) -> str:
    rng = _seeded(v, "passport")
    return "P" + "".join(rng.choice("0123456789") for _ in range(7)) + rng.choice(
        "ABCDEFGHJKLMNPQRSTUVWXYZ"
    )


def _pnr(v: dict) -> str:
    rng = _seeded(v, "pnr", v.get("flight_date", ""))
    return "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))


def _ticket(v: dict) -> str:
    rng = _seeded(v, "ticket", v.get("flight_date", ""))
    return "079-" + "".join(rng.choice("0123456789") for _ in range(10))


def _flight_no(v: dict, leg: str, carrier: str) -> str:
    rng = _seeded(v, "flightno", leg, v.get("flight_date", ""))
    return carrier + "".join(rng.choice("0123456789") for _ in range(3))


def _clock(v: dict, field: str, lo: int, hi: int) -> str:
    rng = _seeded(v, "time", field, v.get("flight_date", ""))
    return f"{rng.randint(lo, hi):02d}:{rng.choice(('00', '10', '20', '25', '35', '40', '50'))}"


def _b36(n: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out or "0"


def pw_hash(pw: str) -> str:
    x = 5381
    for ch in pw:
        x = ((x * 33) ^ ord(ch)) & 0xFFFFFFFF
    return _b36(x)


def roll(apps: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split the live list into the public window and anyone pushed off it.

    The window is the tail of the intake order: a newcomer lands on 46 and
    whoever held line 1 is pushed off. Numbers are positional, so the shift
    renumbers the page, the link list and the PDF in the same pass.
    """
    live = [v for v in apps if not v.get("archived")]
    return live[-ROSTER_MAX:], live[:-ROSTER_MAX] if len(live) > ROSTER_MAX else []


def roster(apps: list[dict]) -> list[dict]:
    """The public window: live applicants, in the order they were added."""
    return roll(apps)[0]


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
    pdf.kv("LMIA", v["lmia"])
    pdf.kv("START DATE", date.fromisoformat(v["start_date"]).strftime("%d %B %Y"))
    pdf.kv("FLIGHT", f"{date.fromisoformat(v['flight_date']):%d %B %Y} - PNR {v['pnr']}")
    pdf.ln(3)

    pdf.para(
        "Your application for a Temporary Work Permit (Caregiver, NOC 44101) is "
        "APPROVED. The visa counterfoil will be placed in your passport."
    )
    pdf.ln(2)
    pdf.head("CONDITIONS OF THE PERMIT")
    pdf.para(
        "1. You may work only for the named employer, in the named occupation.\n"
        "2. The permit is issued for 24 months from the date of entry.\n"
        "3. Report to the settlement officer on arrival; the enclosed arrival "
        "sheet names the pickup and the first-week steps.\n"
        "4. Carry the approval, itinerary and offer letter in hand luggage."
    )
    pdf.ln(2)
    pdf.head("FUNDS")
    pdf.para(
        f"PHP {GOVERNMENT_LOCAL:,} of the settlement funds you paid is IRCC's own "
        "charge and is returned to you on arrival. The handling charge is retained."
    )
    pdf.ln(2)
    pdf.para("This decision is valid for 90 days from the date above.")

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921", SIG2)
    pdf.output(d / "4_approval.pdf")


def create_itinerary(v: dict, flight: date) -> None:
    d = out_dir(v)
    pdf = Doc("Flight Itinerary", letterhead=False)
    pdf.ref = v["ticket"]
    pdf.add_page()
    pdf.h1("ELECTRONIC TICKET AND ITINERARY", 12)
    pdf.sub(f"Ticket {v['ticket']}  |  Booking reference {v['pnr']}")

    pdf.kv("PASSENGER", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("ISSUED", date.today().strftime("%d %B %Y"))
    pdf.ln(3)

    leg1_no = _flight_no(v, "leg1", "PR")
    leg2_no = _flight_no(v, "leg2", "AC")
    dep1, arr1 = _clock(v, "dep1", 6, 12), _clock(v, "arr1", 14, 20)
    dep2, arr2 = _clock(v, "dep2", 16, 21), _clock(v, "arr2", 21, 23)
    day2 = flight + timedelta(days=1)

    pdf.head("SEGMENT 1")
    pdf.kv("FLIGHT", f"PR {leg1_no} - Boeing 777-300ER")
    pdf.kv("FROM", f"Manila (MNL), Terminal 2 - {flight:%d %B %Y} {dep1}")
    pdf.kv("TO", f"Vancouver (YVR), Terminal M - {flight:%d %B %Y} {arr1}")
    pdf.kv("CLASS", "Economy (V), baggage 2 x 23 kg")
    pdf.ln(3)

    pdf.head("SEGMENT 2 - CONNECTION")
    pdf.kv("FLIGHT", f"AC {leg2_no} - Airbus A320")
    pdf.kv("FROM", f"Vancouver (YVR), Terminal M - {day2:%d %B %Y} {dep2}")
    pdf.kv("TO", f"Edmonton (YEG), Main - {day2:%d %B %Y} {arr2}")
    pdf.kv("CLASS", "Economy (V), baggage 2 x 23 kg")
    pdf.ln(3)

    pdf.head("FARE")
    pdf.kv("TOTAL", "PHP 58,240.00 - paid by the employer")
    pdf.kv("ENDORSEMENTS", "NON-REFUNDABLE / CHANGES PHP 4,500 / 24H CHECK-IN")
    pdf.ln(3)

    pdf.para(
        "Check in three hours before departure. The booking reference is the same "
        "on both segments. Show the work permit approval and this itinerary at the "
        "check-in counter and at Canadian immigration."
    )
    pdf.ln(2)
    pdf.para("Carrier: Philippine Airlines / Air Canada. Ticketing agent: GCI Travel Desk.")
    pdf.output(d / "5_itinerary.pdf")


def create_arrival(v: dict, flight: date) -> None:
    d = out_dir(v)
    pdf = Doc("Arrival Sheet")
    pdf.ref = v["file_no"]
    pdf.add_page()
    pdf.h1("ARRIVAL SHEET - EDMONTON", 14)
    pdf.sub(f"Flight {flight:%d %B %Y}  |  Keep this with your passport")

    pdf.kv("NAME", v["name"])
    pdf.kv("ARRIVAL", f"Edmonton (YEG) - {flight + timedelta(days=1):%d %B %Y}")
    pdf.kv("PICKUP", f"{PICKUP_NAME}, {PICKUP_ROLE}")
    pdf.kv("PICKUP TEL", PICKUP_TEL)
    pdf.kv("HOUSING", HOUSING)
    pdf.kv("START OF WORK", date.fromisoformat(v["start_date"]).strftime("%d %B %Y"))
    pdf.ln(3)

    pdf.head("AT THE AIRPORT")
    pdf.para(
        "1. Go to the immigration counter, then the work permit desk. Present the "
        "approval letter, passport and offer letter.\n"
        "2. Collect baggage, then exit through the arrivals doors.\n"
        f"3. Call {PICKUP_TEL} if the pickup is not at the door."
    )
    pdf.ln(2)

    pdf.head("FIRST 72 HOURS")
    pdf.para(
        "1. Collect the keys and the housing orientation from the settlement officer.\n"
        "2. Apply for a Social Insurance Number at Service Canada, Canada Place.\n"
        "3. Open a bank account; bring the passport and the permit.\n"
        "4. Buy a transit pass at the Century Park kiosk.\n"
        "5. Attend the employer orientation the morning before the start date."
    )
    pdf.ln(2)

    pdf.head("SETTLEMENT FUNDS")
    pdf.para(
        f"PHP {GOVERNMENT_LOCAL:,} is returned to you within five working days of "
        "arrival, by the mode you paid from. The handling charge is retained."
    )
    pdf.ln(2)

    pdf.head("EMERGENCY")
    pdf.kv("Agency", f"{AGENCY} - {TEL}")
    pdf.kv("Employer", f"{EMPLOYER} - {PICKUP_TEL}")
    pdf.kv("Emergency", "911")
    pdf.output(d / "6_arrival.pdf")

# ---------------------------------------------------------------- state

STAGE_FILES = [
    (1, "1_job_offer.pdf"),
    (2, "2_receipt.pdf"),
    (3, "3_preapproval.pdf"),
    (4, "4_approval.pdf"),
    (4, "5_itinerary.pdf"),
    (4, "6_arrival.pdf"),
]

STAGE_DATE_KEY = {1: "offer_date", 2: "receipt_date", 3: "preapproval_date"}


def load_apps() -> tuple[list[dict], bool]:
    if not DATA.exists():
        return [], False
    apps = json.loads(DATA.read_text(encoding="utf-8"))
    dirty = False
    for v in apps:
        dirty |= ensure_ids(v)
    return apps, dirty


def save_apps(apps: list[dict]) -> None:
    DATA.write_text(json.dumps(apps, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def ensure_ids(v: dict) -> bool:
    """Fill any identifier a record is missing. Seeded per field, never by order."""
    dirty = False
    if not v.get("token"):
        v["token"] = token()
        dirty = True
    if not v.get("password"):
        v["password"] = password()
        dirty = True
    if not v.get("passport"):
        v["passport"] = passport_no(v)
        dirty = True
    if not v.get("app_ref"):
        v["app_ref"] = _num(v, "app_ref", f"GCI-{date.today().year}-", 5)
        dirty = True
    if not v.get("receipt_no"):
        v["receipt_no"] = _num(v, "receipt_no", "AR-", 6)
        dirty = True
    if not v.get("file_no"):
        v["file_no"] = _num(v, "file_no", f"MNL-{date.today().year}-", 7)
        dirty = True
    if not v.get("lmia"):
        v["lmia"] = _num(v, "lmia", "", 9)
        dirty = True
    return dirty


def sweep(v: dict) -> None:
    """Delete documents above the current stage so a filename can't leak ahead."""
    stage = int(v.get("stage", 1))
    d = out_dir(v)
    for st, name in STAGE_FILES:
        if st > stage:
            p = d / name
            if p.exists():
                p.unlink()


def build(v: dict, number: int | None = None) -> bool:
    stage = int(v.get("stage", 1))
    dirty = ensure_ids(v)
    v.setdefault("revision", 1)
    today = date.today()

    for st, key in STAGE_DATE_KEY.items():
        if stage >= st and not v.get(key):
            v[key] = today.isoformat()
            dirty = True

    if stage >= 4:
        if not v.get("approved"):
            offer = date.fromisoformat(v["offer_date"])
            v["approved"] = (offer + timedelta(days=12)).isoformat()
            dirty = True

        stale = (not v.get("flight_date")
                 or date.fromisoformat(v["flight_date"]) <= today)
        if stale:
            v["flight_date"] = (today + timedelta(days=FLIGHT_LEAD)).isoformat()
            v.pop("pnr", None)
            v.pop("ticket", None)
            dirty = True
        if not v.get("pnr"):
            v["pnr"] = _pnr(v)
            dirty = True
        if not v.get("ticket"):
            v["ticket"] = _ticket(v)
            dirty = True

        flight = date.fromisoformat(v["flight_date"])

        # start_date is frozen, but tied to the flight it was derived from.
        # A flight move recomputes it and bumps the revision.
        if v.get("start_date_source_flight") != v["flight_date"]:
            first = "start_date" not in v
            v["start_date"] = (flight + timedelta(days=START_LEAD)).isoformat()
            v["start_date_source_flight"] = v["flight_date"]
            v["revision"] = int(v.get("revision", 1)) + (0 if first else 1)
            dirty = True

        start_text = date.fromisoformat(v["start_date"]).strftime("%d %B %Y")
    else:
        flight = None
        start_text = "Within 5 days of arrival (flight date to be confirmed)"

    sweep(v)

    if stage >= 1:
        create_job_offer(v, date.fromisoformat(v["offer_date"]), start_text)
    if stage >= 2:
        create_receipt(v, date.fromisoformat(v["receipt_date"]))
    if stage >= 3:
        create_preapproval(v, date.fromisoformat(v["preapproval_date"]))
    if stage >= 4:
        create_approval(v, date.fromisoformat(v["approved"]))
        create_itinerary(v, flight)
        create_arrival(v, flight)

    write_applicant_page(v, number)
    return dirty


# ---------------------------------------------------------------- pages

PAGE_CSS = """
:root { --navy:#122c52; --ink:#181e30; --muted:#5b6a8c; --line:#d7dce8; --bg:#f6f7fb; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
       font:15px/1.55 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
header { background:var(--navy); color:#fff; padding:18px 22px; }
header b { letter-spacing:.06em; font-size:13px; }
header span { display:block; font-size:11.5px; opacity:.72; margin-top:3px; }
main { max-width:760px; margin:0 auto; padding:26px 22px 60px; }
.card { background:#fff; border:1px solid var(--line); border-radius:10px;
        padding:20px 22px; margin-bottom:18px; }
h1 { font-size:20px; margin:0 0 4px; letter-spacing:-.01em; }
h2 { font-size:12px; text-transform:uppercase; letter-spacing:.1em;
     color:var(--muted); margin:0 0 10px; }
p { margin:0 0 10px; }
ul { margin:0; padding-left:18px; }
li { margin-bottom:6px; }
a { color:var(--navy); }
.kv { display:grid; grid-template-columns:150px 1fr; gap:4px 12px; font-size:14px; }
.kv dt { color:var(--muted); }
.kv dd { margin:0; }
.tag { display:inline-block; font-size:11px; font-weight:700; letter-spacing:.08em;
       padding:3px 9px; border-radius:99px; background:#e8f3ec; color:#0e6e3c; }
.tag.wait { background:#eef1f8; color:#5b6a8c; }
.muted { color:var(--muted); font-size:13px; }
footer { text-align:center; font-size:11.5px; color:var(--muted); padding:0 22px 40px; }
#gate { max-width:340px; margin:12vh auto; }
#gate input { width:100%; padding:11px 12px; font-size:15px; border:1px solid var(--line);
              border-radius:8px; margin:10px 0; }
#gate button { width:100%; padding:11px; font-size:15px; border:0; border-radius:8px;
               background:var(--navy); color:#fff; cursor:pointer; }
"""

GATE_JS = """
function h(s){let x=5381;for(let i=0;i<s.length;i++){x=(((x*33)>>>0)^s.charCodeAt(i))>>>0;}
return x.toString(36);}
document.getElementById('g').addEventListener('submit',function(e){
  e.preventDefault();
  if(h(document.getElementById('p').value)===document.getElementById('h').dataset.h){
    document.getElementById('gate').hidden=true;
    document.getElementById('doc').hidden=false;
  } else {
    document.getElementById('e').textContent='Wrong password.';
  }
});
"""


def write_applicant_page(v: dict, number: int | None = None) -> None:
    d = out_dir(v)
    stage = int(v.get("stage", 1))
    docs = [
        (1, "1_job_offer.pdf", "Job offer letter"),
        (2, "2_receipt.pdf", "Payment receipt"),
        (3, "3_preapproval.pdf", "IRCC pre-approval"),
        (4, "4_approval.pdf", "IRCC approval"),
        (4, "5_itinerary.pdf", "Flight itinerary"),
        (4, "6_arrival.pdf", "Arrival sheet"),
    ]
    links = "".join(
        f'<li><a href="{fn}">{label}</a></li>'
        for st, fn, label in docs
        if st <= stage and (d / fn).exists()
    ) or '<li class="muted">No documents issued yet.</li>'

    steps = "".join(
        f'<li>{"Done - " if stage >= st else ""}{label}</li>'
        for st, _, label in [
            (1, "", "Stage 1 processing"),
            (2, "", "Stage 2 settlement funds"),
            (3, "", "Eligibility review"),
            (4, "", "Decision and travel"),
        ]
    )
    tag = ('<span class="tag">Approved</span>' if stage >= STATUS_STAGE
           else '<span class="tag wait">In progress</span>')
    line = f"Line {number}" if number else "Not on the public roster"

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(v['name'])} - {escape(v['app_ref'])}</title>
<style>{PAGE_CSS}</style></head>
<body>
<div id="gate">
  <div class="card">
    <h1>Applicant file</h1>
    <p class="muted">Enter the password the office sent you.</p>
    <form id="g">
      <input id="p" type="password" autocomplete="current-password" autofocus>
      <button type="submit">Open file</button>
    </form>
    <p class="muted" id="e"></p>
    <span id="h" data-h="{pw_hash(v['password'])}" hidden></span>
  </div>
</div>
<div id="doc" hidden>
  <header><b>{escape(AGENCY.upper())}</b>
    <span>{escape(LICENSE)} &middot; {escape(ADDRESS)} &middot; {escape(TEL)}</span></header>
  <main>
    <div class="card">
      <h1>{escape(v['name'])}</h1>
      <p>{tag} &nbsp; <span class="muted">{escape(line)}</span></p>
      <dl class="kv">
        <dt>Application ref.</dt><dd>{escape(v['app_ref'])}</dd>
        <dt>Passport no.</dt><dd>{escape(v['passport'])}</dd>
        <dt>Date of birth</dt><dd>{escape(v['dob'])}</dd>
        <dt>Address</dt><dd>{escape(v['address'])}</dd>
        <dt>LMIA no.</dt><dd>{escape(v['lmia'])}</dd>
        <dt>File no.</dt><dd>{escape(v['file_no'])}</dd>
      </dl>
    </div>
    <div class="card">
      <h2>Documents</h2>
      <ul>{links}</ul>
    </div>
    <div class="card">
      <h2>Progress</h2>
      <ul>{steps}</ul>
      <p class="muted">The placement fee is the employer's. Stage 2 holds IRCC's
      charges, which are returned on arrival; only the handling charge is retained.</p>
    </div>
  </main>
  <footer>File {escape(v['app_ref'])} &middot; revision {int(v.get('revision', 1))}</footer>
</div>
<script>{GATE_JS}</script>
</body></html>
"""
    (d / "index.html").write_text(html, encoding="utf-8")


def write_home(apps: list[dict]) -> None:
    win = roster(apps)
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(AGENCY)} - roster</title>
<style>{PAGE_CSS}</style></head>
<body>
<header><b>{escape(AGENCY.upper())}</b>
  <span>{escape(LICENSE)} &middot; {escape(ADDRESS)}</span></header>
<main>
  <div class="card">
    <h1>Public roster</h1>
    <p>The roster is one page, numbered in intake order, with a fixed block of
    {ROSTER_MAX} lines out of {SLOTS_TOTAL} slots. It shows number, name, age and
    city only.</p>
    <p><a href="applicants.html">Open the roster</a> &mdash;
    {len(win)} of {ROSTER_MAX} lines in use.</p>
  </div>
  <div class="card">
    <h2>Your own file</h2>
    <p class="muted">Each applicant's file sits behind the password the office
    sent. Documents appear there stage by stage.</p>
  </div>
</main>
<footer>Updated {datetime.now():%d %B %Y %H:%M}</footer>
</body></html>
"""
    (OUT_DIR / "index.html").write_text(html, encoding="utf-8")


def write_roster_page(apps: list[dict]) -> None:
    win = roster(apps)
    rows = []
    for i in range(ROSTER_MAX):
        n = i + 1
        if i < len(win):
            v = win[i]
            rows.append(
                f'<tr><td class="n">{n}</td>'
                f'<td><a href="{escape(folder(v))}/index.html">{escape(v["name"])}</a></td>'
                f'<td>{int(v["age"])}</td><td>{escape(v["city"])}</td></tr>'
            )
        else:
            rows.append(f'<tr class="open"><td class="n">{n}</td>'
                        f'<td colspan="3">open</td></tr>')

    table_css = """
table { width:100%; border-collapse:collapse; font-size:14px; }
th, td { text-align:left; padding:7px 10px; border-bottom:1px solid var(--line); }
th { font-size:11px; text-transform:uppercase; letter-spacing:.09em; color:var(--muted); }
td.n { width:52px; color:var(--muted); font-variant-numeric:tabular-nums; }
tr.open td { color:#9aa6c0; font-style:italic; }
"""
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(AGENCY)} - public roster</title>
<style>{PAGE_CSS}{table_css}</style></head>
<body>
<header><b>{escape(AGENCY.upper())}</b>
  <span>Public roster &middot; {len(win)} of {ROSTER_MAX} lines in use</span></header>
<main>
  <div class="card">
    <h1>Public roster</h1>
    <table>
      <thead><tr><th>No.</th><th>Name</th><th>Age</th><th>City</th></tr></thead>
      <tbody>
{chr(10).join(rows)}
      </tbody>
    </table>
  </div>
  <p><a href="index.html">Back</a></p>
</main>
<footer>Updated {datetime.now():%d %B %Y %H:%M} &middot; {escape(LICENSE)}</footer>
</body></html>
"""
    (OUT_DIR / "applicants.html").write_text(html, encoding="utf-8")


def create_roster(apps: list[dict], simple: bool = False) -> None:
    """Public roster PDF. Two side-by-side blocks so 46 lines fit one page.

    Widths total 150 mm against 170 mm of usable width, so no cell can run
    past the right margin. `simple` draws one plain column instead, used as a
    fallback if the table layout is ever rejected.
    """
    win = roster(apps)
    OUT_DIR.mkdir(exist_ok=True)
    pdf = Doc("Public Roster")
    pdf.ref = "ROSTER"
    pdf.add_page()
    pdf.h1("PUBLIC ROSTER", 14)
    pdf.sub(f"{len(win)} of {ROSTER_MAX} lines in use - {SLOTS_TOTAL} slots in the pool - "
            f"updated {datetime.now():%d %B %Y %H:%M}")

    def footer_line() -> None:
        pdf.ln(4)
        pdf.set_font(FAMILY, "", 7.5)
        pdf.set_text_color(110, 110, 110)
        pdf.cell(0, 4, f"{AGENCY}  |  {LICENSE}", align="C",
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_text_color(0, 0, 0)

    if simple:
        pdf.set_font(FAMILY, "", 8)
        for i in range(ROSTER_MAX):
            v = win[i] if i < len(win) else None
            line = (f"{i + 1}.  {v['name']}  ({v['age']}, {v['city']})"
                    if v else f"{i + 1}.  -")
            pdf.cell(0, 5, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        footer_line()
        pdf.output(OUT_DIR / "roster.pdf")
        return

    half = ROSTER_MAX // 2
    widths = (8, 40, 7, 16)          # 71 mm per block, gap 8, 150 mm total
    gap = 8

    pdf.set_font(FAMILY, "B", 7.5)
    pdf.set_fill_color(*NAVY[:3])
    pdf.set_text_color(255, 255, 255)
    for block in range(2):
        for w, label, align in zip(widths, ("NO.", "NAME", "AGE", "CITY"),
                                   ("C", "L", "C", "L")):
            pdf.cell(w, 6.5, label, border=1, fill=True, align=align)
        if block == 0:
            pdf.cell(gap, 6.5, "", border=0)
    pdf.ln()
    pdf.set_text_color(0, 0, 0)

    pdf.set_font(FAMILY, "", 7.5)
    for r in range(half):
        for block in range(2):
            i = r + block * half
            v = win[i] if i < len(win) else None
            pdf.set_fill_color(244, 246, 251) if r % 2 == 0 else pdf.set_fill_color(255, 255, 255)
            vals = (str(i + 1),
                    v["name"][:26] if v else "",
                    str(v["age"]) if v else "",
                    v["city"][:12] if v else "")
            for w, val, align in zip(widths, vals, ("C", "L", "C", "L")):
                pdf.cell(w, 6.2, val, border=1, fill=True, align=align)
            if block == 0:
                pdf.cell(gap, 6.2, "", border=0)
        pdf.ln()

    footer_line()
    pdf.output(OUT_DIR / "roster.pdf")


# ---------------------------------------------------------------- entry

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add")
    ap.add_argument("--passport")
    ap.add_argument("--address")
    ap.add_argument("--city")
    ap.add_argument("--age")
    ap.add_argument("--dob")
    ap.add_argument("--password")
    args = ap.parse_args()

    ensure_assets()
    OUT_DIR.mkdir(exist_ok=True)
    apps, dirty = load_apps()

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

        pw = (args.password or password()).strip()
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
        })
        save_apps(apps)
        apps, _ = load_apps()
        dirty = True

    numbers = {id(v): i + 1 for i, v in enumerate(roster(apps))}

    for v in apps:
        dirty |= build(v, numbers.get(id(v)))
        print(f"{folder(v)}/  stage {v['stage']}  rev {v.get('revision', 1)}  "
              f"pw {v['password']}")

    if dirty:
        save_apps(apps)

    # Public surface: rebuilt every run, same window as the page list. Each
    # writer is isolated so one failure cannot take the other two down.
    win, dropped = roll(apps)
    for writer, name in ((write_home, "home page"),
                         (write_roster_page, "roster page")):
        try:
            writer(apps)
        except Exception as exc:
            print(f"FAILED {name}: {type(exc).__name__}: {exc}")
    try:
        create_roster(apps)
    except Exception as exc:
        print(f"FAILED roster PDF ({type(exc).__name__}: {exc}) - retrying one column")
        create_roster(apps, simple=True)
    print(f"roster pdf: {(OUT_DIR / 'roster.pdf').resolve()}")
    for v in dropped:
        print(f"rolled off: {v['name']} (held line 1, now off the window)")
    print(f"roster: {len(win)} of {ROSTER_MAX} listed, rebuilt "
          f"{datetime.now():%d %B %Y %H:%M}")
    print("done")


if __name__ == "__main__":
    main()
# ===================== PART 2 ENDS HERE - continue with part 3 =====================
# ===================== PART 1 ENDS HERE - continue with part 2 =====================
