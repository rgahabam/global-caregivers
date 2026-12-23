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
import hashlib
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

# Document order. Index + 1 is the stage that first produces the file, which is
# what sweep() keys off, so the two can never drift apart.
DOCS = [
    ("1_job_offer.pdf", "Job offer letter"),
    ("2_receipt.pdf", "Payment receipt - stage 1"),
    ("3_preapproval.pdf", "IRCC pre-approval"),
    ("4_approval.pdf", "IRCC approval"),
    ("5_itinerary.pdf", "Flight itinerary"),
    ("6_arrival.pdf", "Arrival sheet"),
]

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


def _digits(v: dict, kind: str, n: int) -> str:
    rng = _seeded(v, kind)
    return "".join(rng.choice("0123456789") for _ in range(n))


def passport_no(v: dict) -> str:
    rng = _seeded(v, "passport")
    return "P" + "".join(rng.choice("0123456789") for _ in range(7)) + rng.choice(
        "ABCDEFGHJKLMNPQRSTUVWXYZ"
    )


def lmia_no(v: dict) -> str:
    return _digits(v, "lmia", 8)


def app_ref(v: dict) -> str:
    return "GC-" + _digits(v, "app_ref", 6)


def file_no(v: dict) -> str:
    return "MNL-" + _digits(v, "file_no", 8)


def receipt_no(v: dict) -> str:
    return "AR-" + _digits(v, "receipt_no", 7)


def _pnr(v: dict) -> str:
    rng = _seeded(v, "pnr", v.get("flight_date", ""))
    return "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))


def _ticket(v: dict) -> str:
    rng = _seeded(v, "ticket", v.get("flight_date", ""))
    return "079-" + "".join(rng.choice("0123456789") for _ in range(10))


def roster(apps: list[dict]) -> list[dict]:
    """The public window: live applicants, in the order they were added.

    The array order in applicants.json is the intake order, so a record
    appended by --add is always the next line. Once the window is full the
    first entry drops off, every remaining name moves up one place, and the
    newcomer lands on 46. Numbers are positional, so the shift renumbers
    itself on both the page and the PDF.
    """
    live = [v for v in apps if not v.get("archived")]
    return live[-ROSTER_MAX:]


def status(v: dict) -> str:
    """Qualified until the decision issues; approved from stage 4 on."""
    return "APPROVED" if int(v.get("stage", 1)) >= STATUS_STAGE else "QUALIFIED"


# ---------------------------------------------------------------- store

def load_apps() -> tuple[list[dict], bool]:
    if not DATA.exists():
        return [], False
    apps = json.loads(DATA.read_text())
    dirty = False
    for v in apps:
        # Identifiers are seeded from the name and stored, so a later edit to
        # one record can never renumber anyone else.
        for key, fn in (("lmia", lmia_no), ("app_ref", app_ref), ("file_no", file_no)):
            if not v.get(key):
                v[key] = fn(v)
                dirty = True
        if not v.get("receipt_no"):
            v["receipt_no"] = receipt_no(v)
            dirty = True
        if not v.get("token"):
            v["token"] = token()
            dirty = True
        if not v.get("password"):
            v["password"] = password()
            dirty = True
        if not v.get("passport"):
            v["passport"] = passport_no(v)
            dirty = True
        if int(v.get("stage_v", 1)) < STAGE_MODEL:
            v["stage_v"] = STAGE_MODEL
            dirty = True
        if "revision" not in v:
            v["revision"] = 1
            dirty = True
    return apps, dirty


def save_apps(apps: list[dict]) -> None:
    DATA.write_text(json.dumps(apps, indent=2, ensure_ascii=False) + "\n")


def sweep(v: dict) -> None:
    """Delete every document above the current stage."""
    d = out_dir(v)
    stage = int(v.get("stage", 1))
    for i, (name, _) in enumerate(DOCS, start=1):
        if i > stage:
            p = d / name
            if p.exists():
                p.unlink()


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
    pdf.kv("DATE OF BIRTH", v["dob"])
    pdf.kv("LMIA", v["lmia"])
    pdf.kv("OCCUPATION", "Caregiver, NOC 44101, TEER 4")
    pdf.kv("EMPLOYER", EMPLOYER)
    pdf.ln(3)

    pdf.para(
        "Your application for a Temporary Work Permit (Caregiver, NOC 44101) has been "
        "approved. The decision below is final for the file as submitted; the permit "
        "is issued as a visa counterfoil against passport "
        f"{v['passport']} and a work permit is printed at the port of entry."
    )
    pdf.ln(2)
    pdf.head("TERMS OF THE DECISION")
    pdf.para(
        f"1. Employer: {EMPLOYER}, Edmonton, Alberta.\n"
        "2. Occupation: caregiver, NOC 44101, TEER 4. Work permit only, this "
        "occupation and this employer.\n"
        f"3. Validity: 24 months from the date of entry.\n"
        "4. Entry before the counterfoil expiry; travel booked on the itinerary "
        "already on file."
    )
    pdf.ln(2)
    pdf.head("SETTLEMENT FUNDS - HELD")
    pdf.para(
        f"PHP {GOVERNMENT_LOCAL:,} (approx. CAD ${GOVERNMENT_CAD}) of the funds you "
        "paid is IRCC's own charge and is released to you on arrival. The handling "
        f"charge of CAD ${HANDLING_CAD} (PHP {BALANCE_LOCAL - GOVERNMENT_LOCAL:,}) "
        "is retained. The placement fee was the employer's throughout."
    )
    pdf.ln(2)
    pdf.head("BEFORE YOU TRAVEL")
    pdf.para(
        "Carry this decision, the visa counterfoil, the PDOS certificate and the "
        "arrival sheet in hand luggage, not checked. Report to the settlement "
        f"officer named on the arrival sheet on landing: {PICKUP_NAME}, "
        f"{PICKUP_TEL}."
    )

    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921", SIG2)
    pdf.output(d / "4_approval.pdf")


def create_itinerary(v: dict, flight: date) -> None:
    d = out_dir(v)
    pdf = Doc("Flight Itinerary")
    pdf.ref = v["pnr"]
    pdf.rev = int(v.get("revision", 1))
    pdf.add_page()
    pdf.h1("FLIGHT ITINERARY AND TICKET", 14)
    pdf.sub("Issued against the approved work permit - do not rebook without notice")

    pdf.kv("PASSENGER", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("BOOKING REF. (PNR)", v["pnr"])
    pdf.kv("TICKET NO.", v["ticket"])
    pdf.kv("ISSUED", flight.strftime("%d %B %Y"))
    pdf.kv("ROUTING", "Manila (MNL) - Vancouver (YVR) - Edmonton (YEG)")
    pdf.ln(3)

    pdf.head("SEGMENTS")
    pdf.set_font(FAMILY, "", 10)
    pdf.multi_cell(
        0, 5.5,
        f"PR 116   {flight:%d %B %Y}   MNL T2 08:20  ->  YVR M 05:10  (same day)\n"
        f"AC 8126  {flight:%d %B %Y}   YVR M 07:40  ->  YEG 10:05\n",
        new_x=XPos.LMARGIN, new_y=YPos.NEXT,
    )
    pdf.ln(2)
    pdf.para(
        "Checked baggage: two pieces, 23 kg each. Hand luggage: one piece, 7 kg. "
        "Carry the approval decision, passport and PDOS certificate on your person."
    )
    pdf.ln(2)
    pdf.head("ON ARRIVAL AT YEG")
    pdf.para(
        f"{PICKUP_NAME}, {PICKUP_ROLE}, meets the flight at the arrivals hall and "
        f"takes you to the accommodation below. Contact {PICKUP_TEL} if the flight "
        "is delayed or you are held at the counter."
    )
    pdf.kv("ACCOMMODATION", HOUSING)
    pdf.ln(2)
    pdf.para(
        "Report any change of flight to the office before departure. The ticket is "
        "fixed to the approved travel window."
    )
    pdf.output(d / "5_itinerary.pdf")


def create_arrival(v: dict, flight: date) -> None:
    d = out_dir(v)
    pdf = Doc("Arrival Sheet")
    pdf.ref = v["app_ref"]
    pdf.rev = int(v.get("revision", 1))
    pdf.add_page()
    pdf.h1("ARRIVAL SHEET", 14)
    pdf.sub("Keep this with your passport - hand luggage, not checked")

    pdf.kv("NAME", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("ARRIVAL", f"{flight:%d %B %Y}, 10:05, Edmonton International (YEG)")
    pdf.kv("MEETS YOU", f"{PICKUP_NAME} - {PICKUP_TEL}")
    pdf.kv("ROLE", PICKUP_ROLE)
    pdf.kv("ACCOMMODATION", HOUSING)
    pdf.ln(3)

    pdf.head("AT THE PORT OF ENTRY")
    pdf.para(
        "Present the work permit counterfoil and the approval decision to the officer. "
        "The officer prints the work permit at the counter. Do not leave the counter "
        "without it - the permit is the authority to work, not the visa."
    )
    pdf.ln(2)
    pdf.head("FIRST SEVEN DAYS")
    pdf.para(
        "1. Settle into the accommodation; the officer hands over the keys.\n"
        "2. Social Insurance Number (SIN) at Service Canada, Canada Place.\n"
        "3. Alberta Health Care registration.\n"
        "4. Bank account, then payroll details to the employer.\n"
        "5. Report to the care home for orientation before the start date."
    )
    pdf.ln(2)
    pdf.head("SETTLEMENT FUNDS")
    pdf.para(
        f"PHP {GOVERNMENT_LOCAL:,} (approx. CAD ${GOVERNMENT_CAD}) is released to you "
        "on arrival against this sheet. The handling charge is retained and is not "
        "returned."
    )
    pdf.ln(2)
    pdf.head("EMERGENCY")
    pdf.para(
        f"{PICKUP_NAME}, {PICKUP_TEL}. Office hours Manila line {TEL} for anything "
        "the officer cannot resolve."
    )
    pdf.output(d / "6_arrival.pdf")


# ---------------------------------------------------------------- pages

def write_applicant_page(v: dict) -> None:
    d = out_dir(v)
    stage = int(v.get("stage", 1))
    digest = hashlib.sha256(v["password"].encode()).hexdigest()
    items = "".join(
        f'<li><a href="{name}">{escape(label)}</a></li>'
        for i, (name, label) in enumerate(DOCS, start=1)
        if i <= stage
    )
    d.joinpath("index.html").write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(v['name'])} - file</title>
<style>
 body{{font:16px/1.55 system-ui,sans-serif;margin:0;background:#f4f6fa;color:#182030}}
 main{{max-width:640px;margin:0 auto;padding:32px 20px}}
 h1{{font-size:22px;margin:0 0 4px}} .m{{color:#3c4c78;font-size:14px}}
 .badge{{display:inline-block;padding:2px 9px;border-radius:99px;font-size:12px;
  font-weight:700;letter-spacing:.04em;background:#0e6e3c;color:#fff}}
 table{{width:100%;border-collapse:collapse;margin:18px 0;font-size:14px}}
 td{{padding:5px 0;border-bottom:1px solid #dde3ee}} td:first-child{{color:#3c4c78;width:42%}}
 ul{{padding-left:20px}} li{{margin:6px 0}}
 a{{color:#122c52}}
 form{{background:#fff;border:1px solid #dde3ee;border-radius:10px;padding:18px}}
 input{{font:inherit;padding:8px 10px;border:1px solid #c6cfdf;border-radius:7px;width:100%;
  box-sizing:border-box;margin:6px 0 12px}}
 button{{font:inherit;font-weight:600;padding:8px 16px;border:0;border-radius:7px;
  background:#122c52;color:#fff;cursor:pointer}}
 .err{{color:#d80a1a;font-size:14px;min-height:20px}}
</style></head><body><main>
<h1>{escape(v['name'])}</h1>
<p class="m">File {escape(v['app_ref'])} - {escape(v['city'])}</p>
<p><span class="badge">{status(v)}</span></p>
<table>
 <tr><td>Passport</td><td>{escape(v['passport'])}</td></tr>
 <tr><td>LMIA</td><td>{escape(v['lmia'])}</td></tr>
 <tr><td>Employer</td><td>{escape(EMPLOYER)}</td></tr>
 <tr><td>Stage</td><td>{stage} of 4</td></tr>
</table>
<form id="g"><label for="p">Password (sent by the office)</label>
<input id="p" type="password" autocomplete="current-password">
<div class="err" id="e"></div><button>Open file</button></form>
<div id="docs" hidden><h2 style="font-size:16px">Documents</h2><ul>{items}</ul></div>
<script>
const H="{digest}";
async function h(s){{
 const b=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s));
 return [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,"0")).join("");
}}
document.getElementById("g").addEventListener("submit",async ev=>{{
 ev.preventDefault();
 if(await h(document.getElementById("p").value)===H){{
  document.getElementById("g").hidden=true;
  document.getElementById("docs").hidden=false;
  sessionStorage.setItem("ok","1");
 }} else {{
  document.getElementById("e").textContent="Not the password for this file.";
 }}
}});
if(sessionStorage.getItem("ok")==="1"){{
 document.getElementById("g").hidden=true;
 document.getElementById("docs").hidden=false;
}}
</script></main></body></html>
""")


def write_home(apps: list[dict]) -> None:
    live = len([v for v in apps if not v.get("archived")])
    OUT_DIR.joinpath("index.html").write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(AGENCY)}</title>
<style>
 body{{font:16px/1.6 system-ui,sans-serif;margin:0;background:#f4f6fa;color:#182030}}
 main{{max-width:560px;margin:0 auto;padding:64px 20px}}
 h1{{font-size:26px;margin:0 0 6px}} .m{{color:#3c4c78;font-size:14px}}
 .card{{display:block;background:#fff;border:1px solid #dde3ee;border-radius:12px;
  padding:22px;margin-top:26px;text-decoration:none;color:inherit}}
 .card b{{display:block;font-size:17px}} .card span{{color:#3c4c78;font-size:14px}}
</style></head><body><main>
<h1>{escape(AGENCY)}</h1>
<p class="m">{escape(LICENSE)} - licence valid to {LICENSE_VALID_UNTIL:%d %B %Y}</p>
<a class="card" href="applicants.html"><b>Applicant roster</b>
<span>{live} listed of {ROSTER_MAX} - public, number, name, age and city only</span></a>
<p class="m" style="margin-top:26px">Each file is opened with the password sent by
the office. The roster PDF is the same list as the page.</p>
</main></body></html>
""")


def write_roster_page(apps: list[dict]) -> None:
    window = roster(apps)
    rows = []
    for i in range(1, SLOTS_TOTAL + 1):
        if i <= len(window):
            p = window[i - 1]
            rows.append(
                f"<tr><td>{i}</td><td>{escape(p['name'])}</td>"
                f"<td>{p['age']}</td><td>{escape(p['city'])}</td></tr>"
            )
        else:
            rows.append(f'<tr class="open"><td>{i}</td><td>open place</td>'
                        f"<td></td><td></td></tr>")
    OUT_DIR.joinpath("applicants.html").write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Applicant roster - {escape(AGENCY)}</title>
<style>
 body{{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f4f6fa;color:#182030}}
 main{{max-width:640px;margin:0 auto;padding:32px 20px}}
 h1{{font-size:22px;margin:0 0 4px}} .m{{color:#3c4c78;font-size:14px}}
 table{{width:100%;border-collapse:collapse;margin-top:18px;font-size:14px}}
 th{{text-align:left;font-size:12px;letter-spacing:.05em;color:#3c4c78;
  border-bottom:2px solid #c6cfdf;padding:6px 4px}}
 td{{padding:5px 4px;border-bottom:1px solid #e3e8f1}}
 td:first-child{{width:34px;color:#3c4c78;font-variant-numeric:tabular-nums}}
 tr.open td{{color:#8a95ad}}
 a{{color:#122c52}}
</style></head><body><main>
<h1>Applicant roster</h1>
<p class="m">{len(window)} of {ROSTER_MAX} listed - {SLOTS_TOTAL - len(window)} open
place(s) in the pool. <a href="roster.pdf">PDF</a> - <a href="index.html">home</a></p>
<table><thead><tr><th>#</th><th>Name</th><th>Age</th><th>City</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</main></body></html>
""")


def create_roster(apps: list[dict]) -> None:
    """The PDF is the same window, in the same order, as the page list.

    Compact margins and row height so all SLOTS_TOTAL numbered lines fit a
    single A4 page; the trailing lines are the open places.
    """
    window = roster(apps)
    pdf = Doc("Applicant Roster", letterhead=False)
    pdf.ref = "ROSTER"
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()

    pdf.set_font(FAMILY, "B", 13)
    pdf.cell(0, 9, "APPLICANT ROSTER", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(FAMILY, "", 8.5)
    pdf.cell(0, 4.5,
             f"{len(window)} of {ROSTER_MAX} listed - "
             f"{SLOTS_TOTAL - len(window)} open place(s) in the pool",
             align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    widths = (12, 100, 18, 50)
    pdf.set_draw_color(150, 158, 175)
    pdf.set_font(FAMILY, "B", 8.5)
    pdf.cell(widths[0], 6, "#", border="B")
    pdf.cell(widths[1], 6, "NAME", border="B")
    pdf.cell(widths[2], 6, "AGE", border="B", align="C")
    pdf.cell(widths[3], 6, "CITY", border="B", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    row_h = 4.4
    for i in range(1, SLOTS_TOTAL + 1):
        if i <= len(window):
            p = window[i - 1]
            cells = (str(i), p["name"], str(p["age"]), p["city"])
            pdf.set_text_color(0, 0, 0)
        else:
            cells = (str(i), "open place", "", "")
            pdf.set_text_color(138, 149, 173)
        pdf.set_font(FAMILY, "", 9)
        pdf.cell(widths[0], row_h, cells[0], border="B")
        pdf.cell(widths[1], row_h, escape(cells[1]), border="B")
        pdf.cell(widths[2], row_h, cells[2], border="B", align="C")
        pdf.cell(widths[3], row_h, escape(cells[3]), border="B",
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)

    pdf.output(OUT_DIR / "roster.pdf")


# ---------------------------------------------------------------- build

def build(v: dict) -> bool:
    stage = int(v.get("stage", 1))
    dirty = False
    issued = date.today()

    if stage >= 4:
        if not v.get("approved"):
            v["approved"] = issued.isoformat()
            dirty = True
        approved = date.fromisoformat(v["approved"])
        flight = approved + timedelta(days=FLIGHT_LEAD)
        start_text = (flight + timedelta(days=START_LEAD)).strftime("%d %B %Y")
        if not v.get("flight_date"):
            v["flight_date"] = flight.isoformat()
            dirty = True
        if not v.get("pnr"):
            v["pnr"] = _pnr(v)
            dirty = True
        if not v.get("ticket"):
            v["ticket"] = _ticket(v)
            dirty = True
    else:
        flight = None
        start_text = "confirmed once the permit is approved"

    sweep(v)

    if stage >= 1:
        create_job_offer(v, issued, start_text)
    if stage >= 2:
        create_receipt(v, issued)
    if stage >= 3:
        create_preapproval(v, issued)
    if stage >= 4:
        create_approval(v, date.fromisoformat(v["approved"]))
        create_itinerary(v, flight)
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

    for v in apps:
        dirty |= build(v)
        print(f"{folder(v)}/  stage {v['stage']}  rev {v.get('revision', 1)}  "
              f"pw {v['password']}")

    if dirty:
        save_apps(apps)

    # Public surface: rebuilt every run, same window as the page list.
    write_home(apps)
    write_roster_page(apps)
    create_roster(apps)
    print(f"roster: {len(roster(apps))} of {ROSTER_MAX} listed")
    print("done")


if __name__ == "__main__":
    main()
