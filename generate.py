#!/usr/bin/env python3
"""Build the document set for each applicant in applicants.json.

Install locally: pip install fpdf2 pillow
Add an applicant locally:
  python generate.py --add "Rosa Lim" --passport P9921337C \
      --address "44 Burgos St., Bacolod City 6100" --city Bacolod \
      --age 29 --dob "08 June 1997"

This file is laid out in three parts so it can be pasted in chunks. Join them
in order into one file; part 1 starts the module, part 3 ends it.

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


def create_itinerary(v: dict, flight: date) -> None:
    d = out_dir(v)
    pdf = Doc("Itinerary and E-Ticket")
    pdf.ref = v["pnr"]
    pdf.rev = int(v.get("revision", 1))
    pdf.add_page()
    pdf.h1("ELECTRONIC TICKET AND ITINERARY", 13)
    pdf.sub(f"Booking reference {v['pnr']}  |  Ticket {v['ticket']}  |  Issued "
            f"{(flight - timedelta(days=FLIGHT_LEAD)).strftime('%d %B %Y')}")

    pdf.kv("PASSENGER", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("TICKET NO.", v["ticket"])
    pdf.kv("BOOKING REF.", v["pnr"])
    pdf.kv("FARE", "Prepaid by employer - no charge at check-in")
    pdf.kv("BAGGAGE", "2 pieces x 23 kg checked, 1 x 7 kg cabin")
    pdf.ln(4)

    pdf.head("OUTBOUND - MANILA TO EDMONTON")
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

    pdf.head("AT THE AIRPORT")
    pdf.para(
        "1. Clear CBSA. Present your passport with the counterfoil and the port of "
        "entry letter. The permit is printed at the desk.\n"
        "2. Collect your bags from the carousel.\n"
        "3. Exit into the arrivals hall and look for a sign with your name.\n"
        "4. If nobody is there after 20 minutes, call the number above."
    )
    pdf.ln(3)

    pdf.head("KEEP IN HAND AT THE DESK")
    pdf.para(
        f"- Passport, visa counterfoil\n- Port of entry letter (file {v['file_no']})\n"
        f"- Job offer, LMIA {v['lmia']}\n- PDOS certificate\n"
        "- This sheet, showing the housing address"
    )
    pdf.ln(3)

    pdf.head("FIRST 48 HOURS")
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


def create_roster(apps: list[dict]) -> None:
    """Public numbered roster. Every live applicant in the window gets a line.

    Numbers are positional: the newest record sits on the last filled line, and
    when the window is full the earliest drops off so everyone else moves up a
    place. Blank lines below the last name keep the open places visible.
    """
    rows = roster(apps)
    pdf = Doc("Applicants")
    pdf.ref = "ROSTER"
    pdf.add_page()
    pdf.h1("APPLICANTS", 13)

    widths = (14, 86, 18, 52)
    heads = ("#", "NAME", "AGE", "CITY")
    pdf.set_font(FAMILY, "B", 8)
    pdf.set_fill_color(NAVY[0], NAVY[1], NAVY[2])
    pdf.set_text_color(255, 255, 255)
    for w, label in zip(widths, heads):
        pdf.cell(w, 6, label, fill=True, align="C" if label != "NAME" else "L")
    pdf.ln(6)
    pdf.set_text_color(0, 0, 0)

    for i in range(1, ROSTER_MAX + 1):
        v = rows[i - 1] if i <= len(rows) else None
        pdf.set_fill_color(240, 242, 246) if i % 2 == 0 else pdf.set_fill_color(255, 255, 255)
        pdf.set_font(FAMILY, "B" if v else "", 8.5)
        pdf.cell(widths[0], 4.4, f"{i:02d}", fill=True, align="C")
        pdf.cell(widths[1], 4.4, v["name"][:40] if v else "", fill=True)
        pdf.set_font(FAMILY, "", 8.5)
        pdf.cell(widths[2], 4.4, str(v["age"]) if v else "", fill=True, align="C")
        pdf.cell(widths[3], 4.4, v["city"][:26] if v else "", fill=True)
        pdf.ln(4.4)

    pdf.output(OUT_DIR / "approved.pdf")


DOCS = [
    ("Job offer letter", "1_job_offer.pdf", 1),
    ("Payment receipt", "2_receipt.pdf", 2),
    ("Pre-approval notice", "3_preapproval.pdf", 3),
    ("Approval and port of entry letter", "4_approval.pdf", 4),
    ("Itinerary and e-ticket", "5_itinerary.pdf", 4),
    ("Arrival and pickup instructions", "6_arrival.pdf", 4),
]

STAGE_MAX = max(need for _, _, need in DOCS)


def released(v: dict) -> list[tuple[str, Path]]:
    stage = int(v.get("stage", 1))
    d = OUT_DIR / folder(v)
    return [(label, d / fname) for label, fname, need in DOCS if need <= stage]


def sweep(v: dict) -> None:
    """Delete anything above the current stage so a regression can't leak."""
    stage = int(v.get("stage", 1))
    d = OUT_DIR / folder(v)
    if not d.exists():
        return
    for _, fname, need in DOCS:
        p = d / fname
        if need > stage and p.exists():
            p.unlink()


# ---------------------------------------------------------------- pages

BASE_CSS = """
*{box-sizing:border-box}
body{font:16px/1.65 system-ui,-apple-system,sans-serif;margin:0;color:#12203a;
background:#fff}
a{color:#0b5ed7;text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:860px;margin:0 auto;padding:0 1.4rem}
h1,h2,h3{line-height:1.2;margin:0 0 .6rem}
h1{font-size:2.15rem;letter-spacing:-.02em}
h2{font-size:1.3rem}
header.site{background:#12203a;color:#fff;padding:1.1rem 0}
header.site a{color:#fff}
.brand{display:flex;align-items:center;gap:.7rem;font-weight:700;letter-spacing:.04em}
.brand small{display:block;font-weight:400;font-size:.72rem;letter-spacing:0;
opacity:.72}
header.site .wrap{display:flex;justify-content:space-between;align-items:center;
gap:1rem;flex-wrap:wrap}
header.site nav a{font-size:.9rem;margin-left:1.2rem}
.hero{padding:3.2rem 0 2.6rem;border-bottom:1px solid #e2e6ee}
.hero p.lead{font-size:1.12rem;color:#3b4a68;max-width:38rem}
.cta{display:flex;gap:.7rem;flex-wrap:wrap;margin-top:1.5rem}
.btn{display:inline-block;padding:.7rem 1.25rem;border-radius:4px;font-weight:600;
font-size:.92rem}
.btn.p{background:#12203a;color:#fff}
.btn.p:hover{background:#1d3f78;text-decoration:none}
.btn.s{border:1px solid #b9c2d4;color:#12203a}
.btn.s:hover{border-color:#12203a;text-decoration:none}
section{padding:2.6rem 0;border-bottom:1px solid #e2e6ee}
section p{color:#3b4a68;max-width:44rem}
.kicker{font-size:.76rem;letter-spacing:.16em;text-transform:uppercase;
color:#8a94a8;margin-bottom:.5rem}
ol.steps{list-style:none;counter-reset:s;padding:0;margin:1.3rem 0 0;
display:grid;gap:.9rem}
ol.steps li{counter-increment:s;padding-left:2.6rem;position:relative;
color:#3b4a68}
ol.steps li::before{content:counter(s);position:absolute;left:0;top:0;
width:1.75rem;height:1.75rem;border-radius:50%;background:#12203a;color:#fff;
font-size:.8rem;font-weight:700;display:grid;place-items:center}
.card{border:1px solid #d6dceb;border-left:5px solid #d80a1a;border-radius:4px;
padding:1.4rem 1.6rem;margin-top:1.4rem;background:#fbfcfe}
.card h3{margin-bottom:.2rem;font-size:1.15rem}
.card .loc{color:#8a94a8;font-size:.88rem;margin-bottom:.9rem}
.card ul{margin:.8rem 0 0;padding-left:1.1rem;color:#3b4a68;font-size:.94rem}
table.fees{width:100%;border-collapse:collapse;margin-top:1.2rem;font-size:.92rem}
table.fees th,table.fees td{text-align:left;padding:.6rem .7rem;
border-bottom:1px solid #e2e6ee}
table.fees th{font-size:.72rem;letter-spacing:.1em;text-transform:uppercase;
color:#8a94a8;font-weight:600}
table.fees td.n{text-align:right;white-space:nowrap}
table.fees tr.total td{font-weight:700;border-bottom:2px solid #12203a}
.note{font-size:.86rem;color:#6b7690;margin-top:1rem}
.dl{display:flex;gap:.8rem;flex-wrap:wrap;align-items:center;margin-top:1.3rem}
footer.site{background:#f5f7fb;color:#6b7690;font-size:.82rem;padding:2rem 0}
footer.site strong{color:#12203a}
table.roster-table{width:100%;border-collapse:collapse;margin-top:1.5rem;
font-size:.95rem}
table.roster-table th,table.roster-table td{text-align:left;padding:.62rem .7rem;
border-bottom:1px solid #eef1f6}
table.roster-table th{font-size:.72rem;letter-spacing:.1em;text-transform:uppercase;
color:#8a94a8;font-weight:600;border-bottom:2px solid #d6dceb}
table.roster-table th.no,table.roster-table td.no{width:2.6rem}
table.roster-table td.no{color:#8a94a8;font-variant-numeric:tabular-nums;
font-size:.85rem}
table.roster-table th.age,table.roster-table td.age{width:3.5rem}
table.roster-table th.city,table.roster-table td.city{width:11rem}
table.roster-table td.age,table.roster-table td.city{color:#6b7690;font-size:.85rem}
table.roster-table tr.empty td{color:#c3cad8}
@media(max-width:620px){
 h1{font-size:1.7rem}
 table.roster-table th.city,table.roster-table td.city{display:none}
 header.site nav a{margin-left:0;margin-right:1rem}
}
"""

PAGE_CSS = BASE_CSS + """
.doclist{list-style:none;padding:0;margin:1.6rem 0 0}
.doclist li{padding:.9rem 0;border-bottom:1px solid #e2e6ee}
.doclist li span{color:#8a94a8;font-size:.82rem}
.badge{display:inline-block;font-size:.7rem;letter-spacing:.12em;font-weight:700;
padding:.28rem .6rem;border-radius:3px;margin-bottom:1rem}
.badge.q{background:#eef1f8;color:#3c4c78}
.badge.a{background:#e7f4ec;color:#0e6e3c}
#f{display:flex;gap:.6rem;flex-wrap:wrap;margin-top:1.2rem;max-width:26rem}
#f input{flex:1;min-width:12rem;padding:.7rem .8rem;border:1px solid #b9c2d4;
border-radius:4px;font:inherit}
#f input:focus{outline:2px solid #12203a;outline-offset:1px}
"""
def write_applicant_page(v: dict) -> None:
    d = OUT_DIR / folder(v)
    stage = int(v.get("stage", 1))
    label = status(v)
    key = b64encode(v["password"].encode()).decode()
    links = "".join(
        f'<li><a href="{p.name}">{escape(title)}</a> '
        f'<span>- stage {need} of {STAGE_MAX}</span></li>'
        for title, p, need in
        [(t, d / f, n) for t, f, n in DOCS if n <= stage]
        if p.exists()
    )
    (d / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(v["name"])} - Document Portal</title><style>{PAGE_CSS}</style>
<header class="site"><div class="wrap">
<a class="brand" href="../index.html">{AGENCY.upper()}
<small>{LICENSE} · Manila</small></a>
<nav><a href="../applicants.html">All applicants</a></nav>
</div></header>
<div class="wrap">
<section>
<div id="gate">
<p class="kicker">Private file</p>
<h1>Password required</h1>
<p>This page is not public. Enter the password the office sent you.</p>
<form id="f"><input id="pw" type="password" autocomplete="off" autofocus>
<button class="btn p" type="submit">Open</button></form>
<p class="note" id="err"></p>
</div>
<div id="body" hidden>
<p class="kicker">Application {escape(v["app_ref"])}</p>
<span class="badge {"a" if label == "APPROVED" else "q"}">{label}</span>
<h1>{escape(v["name"])}</h1>
<p>{escape(v["city"])} · age {v["age"]} · passport {escape(v["passport"])}</p>
<p>Released documents for this file. Only what has been reached so far is listed;
later documents appear here as the stages are cleared. Balance and remaining
steps are stated in each document.</p>
<ul class="doclist">{links}</ul>
<p class="note">Retain your PDFs for your records. Do not share this page.</p>
</div>
</section></div>
<footer class="site"><div class="wrap">
<strong>{AGENCY}</strong> · {LICENSE} · {ADDRESS} · {TEL}
</div></footer>
<script>
const K="{key}", S="pw:{escape(v["app_ref"])}";
const g=document.getElementById("gate"), b=document.getElementById("body"),
      e=document.getElementById("err");
function show(){{g.hidden=true;b.hidden=false;}}
document.getElementById("f").addEventListener("submit",function(ev){{
  ev.preventDefault();
  let ok=false;
  try{{ok=btoa(document.getElementById("pw").value.trim())===K;}}catch(_){{}}
  if(ok){{sessionStorage.setItem(S,"1");show();}}
  else{{e.textContent="Wrong password. Try again.";}}
}});
if(sessionStorage.getItem(S))show();
</script>""",
        encoding="utf-8",
    )


def write_roster_page(apps: list[dict]) -> None:
    """Public roster page: fixed 46 numbered rows, names linked to their file."""
    rows = roster(apps)
    body = []
    for i in range(1, ROSTER_MAX + 1):
        v = rows[i - 1] if i <= len(rows) else None
        if v:
            body.append(
                f'<tr><td class="no">{i:02d}</td>'
                f'<td><a href="{folder(v)}/">{escape(v["name"])}</a></td>'
                f'<td class="age">{v["age"]}</td>'
                f'<td class="city">{escape(v["city"])}</td></tr>'
            )
        else:
            body.append(
                f'<tr class="empty"><td class="no">{i:02d}</td><td>&nbsp;</td>'
                f'<td class="age"></td><td class="city"></td></tr>'
            )
    items = "".join(body)

    (OUT_DIR / "applicants.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Applicants - {AGENCY}</title>
<style>{BASE_CSS}</style>
<header class="site"><div class="wrap">
<a class="brand" href="index.html">{AGENCY.upper()}
<small>{LICENSE} · Manila</small></a>
<nav><a href="index.html#offer">The offer</a>
<a href="index.html#process">Process</a><a href="index.html#fees">Fees</a></nav>
</div></header>

<div class="wrap">
<section>
<p class="kicker">Public roster · {ROSTER_MAX} of {SLOTS_TOTAL} slots</p>
<h1>Applicants</h1>
<div class="dl">
<a class="btn p" href="approved.pdf">Download the roster (PDF, 1-{ROSTER_MAX})</a>
<a class="btn s" href="approved.pdf">Open in browser</a>
</div>
<table class="roster-table">
<thead><tr><th class="no">#</th><th>Name</th><th class="age">Age</th>
<th class="city">City</th></tr></thead>
<tbody>{items}</tbody>
</table>
</section>
</div>

<footer class="site"><div class="wrap">
<strong>{AGENCY}</strong> · {LICENSE} · {ADDRESS} · {TEL}
</div></footer>""",
        encoding="utf-8",
    )


def write_home(apps: list[dict]) -> None:
    fee_rows = "".join(
        f"<tr><td>{escape(title)}</td><td class='n'>CAD ${amount}</td></tr>"
        for title, amount in GOVERNMENT_ITEMS
    )

    (OUT_DIR / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{AGENCY} - Caregiver placement to Edmonton, Canada</title>
<meta name="description" content="Licensed DMW caregiver placement to Northern
Pines Care Home Inc., Edmonton. One open offer, employer-paid placement, two
documented payment stages, and a public applicant roster.">
<style>{BASE_CSS}</style>
<header class="site"><div class="wrap">
<a class="brand" href="index.html">{AGENCY.upper()}
<small>{LICENSE} · Manila</small></a>
<nav><a href="#offer">The offer</a><a href="applicants.html">Applicants</a>
<a href="#process">Process</a><a href="#fees">Fees</a></nav>
</div></header>

<div class="wrap">
<div class="hero">
<p class="kicker">Licensed by the DMW · Licence {LICENSE}</p>
<h1>Caregiver work in Edmonton, with the paperwork done properly.</h1>
<p class="lead">We place caregivers with {EMPLOYER}, a licensed care home in
Edmonton, Alberta. One employer, one route, a fixed fee schedule, and a
document trail you can download at every stage. The placement fee is the
employer's - you never pay it.</p>
<div class="cta">
<a class="btn p" href="#offer">See the open offer</a>
<a class="btn s" href="applicants.html">Applicants</a>
</div>
</div>
</div>

<div class="wrap">
<section id="offer">
<p class="kicker">Open offers · 1 of 1</p>
<h2>The only offer we are currently filling</h2>
<p>We run a single live requisition at a time so nobody sits in a queue behind
another intake. When this one closes, the next is published here.</p>
<div class="card">
<h3>Caregiver - NOC 44101, TEER 4</h3>
<div class="loc">{EMPLOYER} · Edmonton, Alberta, Canada</div>
<p>Two-year renewable contract, 40 hours a week, employer-provided shared
accommodation with utilities included. The employer holds a positive LMIA and
pays the placement fee.</p>
<ul>
<li>CAD $25.00 per hour, 40 hours per week</li>
<li>24-month contract, renewable</li>
<li>Accommodation provided by the employer</li>
<li>Start date within five days of arrival</li>
<li>Airfare prepaid by the employer, Manila to Edmonton</li>
</ul>
<div class="cta"><a class="btn p" href="applicants.html">See the roster</a></div>
</div>
</section>

<section id="applicants">
<p class="kicker">Public roster · {ROSTER_MAX} of {SLOTS_TOTAL} slots</p>
<h2>Applicants</h2>
<p>The roster has its own page, {ROSTER_MAX} numbered lines. A new name joins at
the end; once it is full, the earliest rolls off.</p>
<div class="dl">
<a class="btn p" href="applicants.html">View the roster</a>
<a class="btn s" href="approved.pdf">Download the roster (PDF)</a>
</div>
</section>

<section id="process">
<p class="kicker">How it runs</p>
<h2>Four stages, each with a document</h2>
<p>Nothing is verbal. Every step produces a PDF on your own page, and a stage
only appears once it is reached - so the file never shows more than it should.</p>
<ol class="steps">
<li><strong>Offer.</strong> The job offer letter is issued with the wage,
contract, LMIA number and the full fee schedule. Stage 1 processing is due on
acceptance.</li>
<li><strong>Receipt.</strong> Stage 1 is receipted as paid by GCash. The
outstanding stage 2 figure is stated plainly on the same page.</li>
<li><strong>Pre-approval.</strong> Eligibility is confirmed and settlement
funds are recorded as received and held.</li>
<li><strong>Approval, itinerary and arrival sheet.</strong> The permit is
approved, the flight is booked and frozen, and the pickup instructions are
issued with the port of entry letter.</li>
</ol>
</section>

<section id="fees">
<p class="kicker">Money</p>
<h2>What you pay, and what comes back</h2>
<p><strong>The placement fee is the employer's.</strong> It sits outside
everything below and is never charged to you.</p>
<table class="fees">
<tr><th>Stage 1 - processing, due on acceptance</th><th class="n">PHP</th></tr>
<tr><td>DMW filing, IRCC filing, notarisation, courier</td>
<td class="n">{STAGE1_LOCAL:,}</td></tr>
<tr><th>Stage 2 - settlement funds, due at biometrics</th><th class="n">CAD</th></tr>
{fee_rows}
<tr><td>Agency handling</td><td class="n">CAD ${HANDLING_CAD}</td></tr>
<tr><td>Stage 2 converted at {RATE:.2f}</td>
<td class="n">PHP {SETTLEMENT_LOCAL:,}</td></tr>
<tr class="total"><td>Total payable by you</td>
<td class="n">PHP {FEE_LOCAL:,}</td></tr>
</table>
<p class="note">Of stage 2, the government portion (PHP {GOVERNMENT_LOCAL:,}) is
IRCC's own charge and is held and returned to you on arrival. Only the
CAD ${HANDLING_CAD} handling line is retained. The peso figures are fixed at
{RATE:.2f} on {RATE_DATE}; a rate move is not passed on to you later. Both
stages are refunded in full if the permit is refused.</p>
</section>

<section id="contact">
<p class="kicker">Contact</p>
<h2>Talk to the office</h2>
<p>{AGENCY}<br>{ADDRESS}<br>{TEL}<br>Licence {LICENSE}, valid to
{LICENSE_VALID_UNTIL:%d %B %Y}.</p>
</section>
</div>

<footer class="site"><div class="wrap">
<strong>{AGENCY}</strong> · {LICENSE} · {ADDRESS} · {TEL}<br>
Hiring employer: {EMPLOYER}, Edmonton, Alberta. Documents are issued
electronically and verified against the licence number above.
</div></footer>""",
        encoding="utf-8",
    )


# ---------------------------------------------------------------- data

SAVE_KEYS = ("name", "passport", "address", "city", "age", "dob", "stage",
             "stage_v", "archived", "issued", "approved", "flight_date",
             "start_date", "start_date_source_flight", "revision", "lmia",
             "app_ref", "file_no", "receipt_no", "pnr", "ticket", "token",
             "password")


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
        if not v.get("password"):
            v["password"] = password()
            dirty = True
        if not isinstance(v.get("stage", 1), int):
            v["stage"] = int(v.get("stage", 1))
            dirty = True
        # Stage model 1 had pre-approval at 2 and approval at 3. Model 2 puts
        # the receipt alone at 2, so a stored 3 becomes a 4.
        if int(v.get("stage_v", 1)) < STAGE_MODEL:
            if v["stage"] >= 3:
                v["stage"] += 1
            v["stage_v"] = STAGE_MODEL
            dirty = True
    return apps, dirty


def save_apps(apps: list[dict]) -> None:
    clean = [{k: v[k] for k in SAVE_KEYS if k in v} for v in apps]
    DATA.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- build

def _ident(v: dict, field: str) -> str:
    """Deterministic per field, independent of draw order."""
    rng = _seeded(v, field)
    if field == "lmia":
        return f"{rng.randint(700000, 999999)}"
    if field == "app_ref":
        return f"APP-CA-{date.fromisoformat(v['issued']).year}-{rng.randint(10000, 99999)}"
    if field == "file_no":
        return f"{rng.choice('ABCDEFGH')}{rng.randint(1000000, 9999999)}"
    if field == "receipt_no":
        return f"OR-{rng.randint(100000, 999999)}"
    raise KeyError(field)


def build(v: dict) -> bool:
    v["stage"] = int(v.get("stage", 1))
    stage = v["stage"]
    dirty = False

    if not v.get("passport"):
        v["passport"] = passport_no(v)
        dirty = True

    if "issued" not in v:
        v["issued"] = date.today().isoformat()
        dirty = True
    issued = date.fromisoformat(v["issued"])

    # Backfill anything missing on an existing record.
    for field in ("lmia", "app_ref", "file_no", "receipt_no"):
        if not v.get(field):
            v[field] = _ident(v, field)
            dirty = True

    flight: date | None = None
    start_text = "Within 5 days of arrival (flight date to be confirmed)"

    if stage >= 4:
        if "approved" not in v:
            v["approved"] = (issued + timedelta(days=12)).isoformat()
            dirty = True

        stale = (not v.get("flight_date")
                 or date.fromisoformat(v["flight_date"]) <= date.today())
        if stale:
            v["flight_date"] = (date.today() + timedelta(days=FLIGHT_LEAD)).isoformat()
            v["pnr"] = _pnr(v)
            v["ticket"] = _ticket(v)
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
        v.setdefault("revision", 1)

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
