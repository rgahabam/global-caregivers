#!/usr/bin/env python3
"""Build the document set for each applicant in applicants.json.

Install locally: pip install fpdf2 pillow
Add an applicant locally:
  python generate.py --add "Rosa Lim" --passport P9921337C \
      --address "44 Burgos St., Bacolod City 6100" --city Bacolod \
      --age 29 --dob "08 June 1997"

List the page passwords:
  python generate.py --show

Take someone off the roster (keeps the page, asks nothing):
  python generate.py --cancel "Rosa Lim"
Put them back:
  python generate.py --restore "Rosa Lim"

Stages: 1 offer. 2 receipt. 3 pre-approval. 4 approval, itinerary and arrival
sheet, and the flight is frozen. The LMIA approval letter and its two annexes
are office-held from stage 1 and never appear in the worker's own list.
Documents above the current stage are deleted on rebuild, so a guessable
filename can't leak a later stage.
Set "archived": true to drop someone off the roster while keeping their page.

The roster is a fixed 46 numbered rows out of 50 slots, so the open place is
always visible. A new applicant enters at the tail and the earliest falls off
once the list is full. The roster page and its PDF are password-gated; nothing
public links past the password box.

Each applicant's own page sits behind a password generated at intake. It is
printed to the console on every run, listed by --show, and dumped to
passwords.txt at the repo root.

Two office passwords are fixed in this file, next to the agency constants:

  OFFICE_PASSWORD  unlocks the LMIA file, its annexes and roster links
  ROSTER_PASSWORD  opens applicants.html and its PDF, and nothing else

They are separate so roster access does not carry the LMIA file. Nothing is
generated and no extra file is needed - edit the two constants to change them,
then rebuild.

The job offer is the employer's own letter on the employer's masthead: their
mark, their business number and their contact line. No agency letterhead, no
footer, no address block. It follows the section order of the employer's paper
offer - position details, responsibilities, accommodation, important
information, fees, acceptance - and closes on the signature over the employer's
administrator, then the worker's own sign-and-date block.

The placement fee is the employer's. The worker pays processing (stage 1) and
IRCC's own charges (stage 2), which are held and returned on arrival. Only the
handling charge inside stage 2 is retained.

Identifiers are seeded per field from the name, never from draw order, so
adding a passport to one applicant cannot shift another's LMIA.

Payment is recorded with no payee name and no mode. The receipt acknowledges
the stage 1 amount only and states stage 2 as outstanding.

Files are named after the applicant, so a download keeps its owner: the offer is
"<name>-job-offer.pdf", the LMIA approval "<name>-LMIA.pdf" and its annexes
"<name>-LMIA-annex.pdf".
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
KEYS = Path("passwords.txt")
LOGO = ASSET_DIR / "logo.png"
EMPLOYER_LOGO = ASSET_DIR / "employer-logo.png"
SIG = ASSET_DIR / "signature.png"
SIG2 = ASSET_DIR / "signature2.png"
SIG3 = ASSET_DIR / "signature3.png"
FLAG = ASSET_DIR / "flag.png"

# Bump when the signature drawing changes so an existing checkout redraws its
# signatures once. A signature dropped in by hand survives while the marker is
# there - delete the marker file to force a redraw.
SIG_STAMP = ASSET_DIR / ".signature-style"
SIG_STYLE = "3"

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

# Fixed office passwords. Change them here and rebuild.
# OFFICE opens the LMIA file, its annexes and roster links on a profile.
# ROSTER opens applicants.html and its PDF, and nothing else.
OFFICE_PASSWORD = "GCI-office-2026"
ROSTER_PASSWORD = "GCI-roster-2026"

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
OFFER_DAYS = 15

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
PEN = (20, 32, 96, 255)
BLACK = (14, 14, 18, 255)
PINE = (16, 74, 52, 255)
BONE = (240, 247, 242, 255)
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

# Employer facts carried on the LMIA sheet, as filed.
CRA_BN = "7399184420"
LMIA_CONTACT = "BERGSTROM"
LMIA_CONTACT_TEL = "+17804217740"
LMIA_CONTACT_TITLE = "ADMINISTRATOR"
LMIA_ADDRESS = "10425 111 Avenue NW"
LMIA_CITY = "Edmonton, AB T5H 4G6. Canada."
LMIA_POSITIONS = 12
LMIA_NOC = "44101 - HOME SUPPORT WORKERS, CAREGIVERS AND RELATED OCCUPATIONS"
LMIA_WAGE = "$ 25.00/ Hourly CAD"

# The employer's own masthead, as it appears on the offer letter.
EMPLOYER_EMAIL = "info@northernpinescare.ca"
EMPLOYER_TEL = "+1 (780) 421-7740"
EMPLOYER_STREET = f"{LMIA_ADDRESS}, Edmonton, AB T5H 4G6"
EMPLOYER_SIGNER = LMIA_CONTACT.title()

# Service Canada processing office and the officer who signs.
SC_CENTRE = "4834 Worker Requirement Branch"
SC_OFFICE = "Center 9820 Employer Service"
SC_OFFICE_ADDRESS = "#2490-134 Boundary Road, Calgary, AB, Canada"
SC_OFFICER = "ANTOON FLEXI"
SC_OFFICER_ROLE = "Foreign worker program officer"
SC_REP = "MARIA REYES"
NOC_URL = "http://www.esdc.gc.ca"
STANDARDS_URL = "http://www.labour.gc.ca/eng/regulated.shtml"
CIC_URL = "https://www.cic.gc.ca"
TWFP_URL = "https://www.canada.ca/en/employment-social-development.html"

LEAF = [
    (0.500, 0.000), (0.440, 0.180), (0.320, 0.110), (0.355, 0.290),
    (0.180, 0.230), (0.255, 0.370), (0.030, 0.400), (0.215, 0.560),
    (0.170, 0.660), (0.450, 0.640), (0.430, 0.900), (0.500, 0.860),
    (0.570, 0.900), (0.550, 0.640), (0.830, 0.660), (0.785, 0.560),
    (0.970, 0.400), (0.745, 0.370), (0.820, 0.230), (0.645, 0.290),
    (0.680, 0.110), (0.560, 0.180),
]

# Boughs of the pine on the employer's mark: apex, half-width, foot, per tier.
PINE_TIERS = ((0.150, 0.200, 0.470), (0.330, 0.290, 0.630), (0.510, 0.380, 0.790))

# Hands. "plain" is the officer's and the coordinator's; "bold" is the
# employer's, in black ink and a much wider, shorter hand.
SIG_HANDS = {
    "plain": {"ink": PEN, "cap": 1.0, "amp": 1.0, "letters": (6, 9),
              "press": 1.0, "reach": 1.0},
    "bold": {"ink": BLACK, "cap": 1.45, "amp": 1.25, "letters": (4, 6),
             "press": 1.5, "reach": 1.65},
}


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


def make_employer_logo(path: Path) -> None:
    """The employer's mark: a pine in a ringed green disc."""
    s = 320
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, s - 4, s - 4), fill=PINE)
    d.ellipse((22, 22, s - 22, s - 22), outline=(198, 214, 204, 255), width=5)
    cx = s / 2
    for apex, half, foot in PINE_TIERS:
        d.polygon([(cx, s * apex), (cx - s * half, s * foot),
                   (cx + s * half, s * foot)], fill=BONE)
    d.rectangle((cx - s * 0.042, s * 0.760, cx + s * 0.042, s * 0.880), fill=BONE)
    img.save(path)


def make_flag(path: Path) -> None:
    w, h = 300, 200
    img = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w // 4, h), fill=RED)
    d.rectangle((w - w // 4, 0, w, h), fill=RED)
    _leaf(d, w / 2, h * 0.52, h * 0.80, RED)
    img.save(path)


def _spline(pts: list[tuple[float, float]], steps: int = 14) -> list[tuple[float, float]]:
    """Catmull-Rom through the control points, so the stroke flows as a pen would."""
    if len(pts) < 3:
        return list(pts)
    ext = [pts[0], *pts, pts[-1]]
    out = [pts[0]]
    for i in range(len(ext) - 3):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        for s in range(1, steps + 1):
            t = s / steps
            t2, t3 = t * t, t * t * t
            out.append((
                0.5 * (2 * p1[0] + (-p0[0] + p2[0]) * t
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3),
                0.5 * (2 * p1[1] + (-p0[1] + p2[1]) * t
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3),
            ))
    return out


def make_signature(path: Path, seed: int, hand: str = "plain") -> None:
    """A handwritten scrawl: entry stroke, capital loop, cursive body, flourish.

    Drawn as one continuous tapered stroke, then scaled to fit the canvas so no
    seed can run off the edge. The hand sets ink, capital height, body width,
    stroke weight and the length of the flourish.
    """
    style = SIG_HANDS[hand]
    rng = random.Random(seed)
    w, h = 560, 200
    base = 130.0
    x = 0.0
    cap = style["cap"]
    amp = style["amp"]
    ctrl: list[tuple[float, float]] = [(x, base)]

    def body(adv: float, up: float, down: float, lean: float) -> None:
        nonlocal x
        ctrl.extend([
            (x + adv * 0.22, base - up * 0.72),
            (x + adv * 0.58 - lean, base - up),
            (x + adv * 0.70 + lean, base - up * 0.50),
            (x + adv * 0.62, base + down * 0.45),
            (x + adv, base + rng.uniform(-2.5, 2.5)),
        ])
        x += adv

    # Capital: a long rise, a loop over the top and a fall back to the line.
    ctrl.extend([(x + 8 * cap, base - 34 * cap), (x + 26 * cap, base - 78 * cap),
                 (x + 56 * cap, base - 92 * cap), (x + 74 * cap, base - 60 * cap),
                 (x + 60 * cap, base - 22 * cap), (x + 78 * cap, base - 6 * cap)])
    x = 78 * cap

    for _ in range(rng.randint(*style["letters"])):
        body(
            rng.uniform(20, 33) * (1 + (amp - 1) * 0.5),
            (rng.uniform(48, 74) if rng.random() < 0.22 else rng.uniform(20, 40)) * amp,
            (rng.uniform(26, 44) if rng.random() < 0.20 else rng.uniform(0, 8)) * amp,
            rng.uniform(3, 9),
        )

    # Trailing flourish, sweeping out and curling back under the name.
    reach = style["reach"]
    ctrl.extend([(x + 16 * reach, base + 14), (x + 58 * reach, base + 26),
                 (x + 104 * reach, base + 14), (x + 132 * reach, base - 8),
                 (x + 150 * reach, base - 2)])

    pts = _spline(ctrl)
    minx = min(p[0] for p in pts)
    maxx = max(p[0] for p in pts)
    miny = min(p[1] for p in pts)
    maxy = max(p[1] for p in pts)
    scale = min((w - 70) / (maxx - minx), (h - 60) / (maxy - miny))

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ox = (w - (maxx - minx) * scale) / 2 - minx * scale
    oy = (h - (maxy - miny) * scale) / 2 - miny * scale
    mapped = [(p[0] * scale + ox, p[1] * scale + oy) for p in pts]

    # Pen pressure: light on the entry, heavy through the body, light on the
    # exit, so the stroke reads as a hand rather than a ruled line.
    press = min(1.15, max(0.75, scale * 1.4)) * style["press"]
    n = len(mapped)
    for i, (px, py) in enumerate(mapped):
        t = i / (n - 1)
        r = (1.0 + 3.6 * math.sin(math.pi * t) ** 0.55) * press / 2
        d.ellipse((px - r, py - r, px + r, py + r), fill=style["ink"])
    img.save(path)


def ensure_assets() -> None:
    ASSET_DIR.mkdir(exist_ok=True)
    if not LOGO.exists():
        make_logo(LOGO)
    if not EMPLOYER_LOGO.exists():
        make_employer_logo(EMPLOYER_LOGO)
    if not FLAG.exists():
        make_flag(FLAG)
    stale = (not SIG.exists() or not SIG2.exists() or not SIG3.exists()
             or not SIG_STAMP.exists()
             or SIG_STAMP.read_text(encoding="utf-8").strip() != SIG_STYLE)
    if stale:
        make_signature(SIG, 7)
        make_signature(SIG2, 19)
        make_signature(SIG3, 47, "bold")
        SIG_STAMP.write_text(SIG_STYLE + "\n", encoding="utf-8")


# ---------------------------------------------------------------- helpers

def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "applicant"


def file_stem(name: str) -> str:
    """Hyphenated name for a download filename, e.g. Anna-Lim."""
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "applicant"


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


def doc_path(v: dict, fname: str) -> Path:
    """Resolve a document name. The offer, the LMIA and its annex carry the name."""
    d = OUT_DIR / folder(v)
    stem = file_stem(v["name"])
    if fname == "1_job_offer.pdf":
        return d / f"{stem}-job-offer.pdf"
    if fname == "7_lmia.pdf":
        return d / f"{stem}-LMIA.pdf"
    if fname == "8_lmia_annex.pdf":
        return d / f"{stem}-LMIA-annex.pdf"
    return d / fname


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


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def roster(apps: list[dict]) -> list[dict]:
    """The public window: live applicants only, newest last, capped."""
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

    def __init__(self, title: str = "Official Document", letterhead: bool = True,
                 plain: bool = False):
        super().__init__(format="A4")
        self.letterhead = letterhead
        self.plain = plain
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
        if self.plain:
            return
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
        if self.plain or not self.letterhead:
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


class GovDoc(Doc):
    """ESDC sheet: Canada mark, LMIA number, ruled foot. Office only."""

    page_labels: dict[int, str] = {}

    def __init__(self, lmia: str, title: str = "LMIA Confirmation"):
        super().__init__(title, letterhead=False)
        self.lmia = lmia
        self.page_labels = {}
        self.set_auto_page_break(True, 26)
        self.set_margins(22, 20, 22)

    def header(self):
        self.image(str(FLAG), x=self.l_margin, y=11, w=10)
        self.set_font(FAMILY, "B", 8.5)
        self.set_text_color(0, 0, 0)
        for line in ("Government", "of Canada"):
            self.set_xy(self.l_margin + 13, self.get_y() if self.get_y() > 11 else 11)
            self.cell(0, 3.7, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FAMILY, "", 8.5)
        for line in ("Gouvernement", "du Canada"):
            self.set_x(self.l_margin + 13)
            self.cell(0, 3.7, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_xy(self.l_margin, 11)
        self.set_font(FAMILY, "B", 8.5)
        self.cell(0, 4, f"LMIA # {self.lmia}", align="R")
        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.8)
        self.line(self.l_margin, 32, self.w - self.r_margin, 32)
        self.set_line_width(0.2)
        self.set_y(40)
        self.set_font(FAMILY, "", 9)

    def footer(self):
        self.set_y(-16)
        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.4)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.line(self.l_margin, self.get_y() + 1.4, self.w - self.r_margin,
                  self.get_y() + 1.4)
        self.set_line_width(0.2)
        self.set_font(FAMILY, "", 7.5)
        self.set_text_color(50, 50, 50)
        label = self.page_labels.get(self.page_no(), f"Page {self.page_no()}")
        self.set_y(-11)
        self.cell(0, 4, datetime.now().strftime("%m-%d-%Y %I:%M %p"), align="L")
        self.set_y(-11)
        self.cell(0, 4, label, align="C")
        self.set_y(-11)
        self.set_font(FAMILY, "B", 9)
        self.cell(0, 4, "Canada", align="R")
        self.set_text_color(0, 0, 0)

    def body(self, text: str, size: float = 9, h: float = 4.9):
        self.set_font(FAMILY, "", size)
        self.multi_cell(0, h, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)

    def field(self, label: str, value: str, lw: float = 58):
        self.set_font(FAMILY, "", 9)
        self.cell(lw, 5.4, label)
        self.multi_cell(0, 5.4, value, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def pair(self, label: str, value: str, lw: float = 66):
        """Two-column row. The label column is sized so nothing can collide."""
        self.set_font(FAMILY, "", 8.5)
        self.cell(lw, 6.2, label)
        x = self.get_x()
        self.multi_cell(self.w - self.r_margin - x, 6.2, value,
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def bullet(self, text: str):
        self.set_font(FAMILY, "", 9)
        self.set_x(self.l_margin + 6)
        self.multi_cell(self.w - self.l_margin - self.r_margin - 6, 4.9, f"\u2022  {text}",
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1)


class LmiaDoc(GovDoc):
    """Service Canada approval: barcode, letterhead rule, ruled foot, 3 pages.

    The letter ends on the signature. There is no C.C. leaf, so the annexes
    follow on at page 4 of their own 12-page run.
    """

    PAGES = 3

    def __init__(self, lmia: str, code: str, title: str = "LMIA Approval"):
        super().__init__(lmia, title)
        self.code = code
        self.foot_code = f"{code}-JBC5-g76D4-{lmia}.0945121767860"
        self.set_margins(20, 20, 20)

    def header(self):
        self._barcode(self.l_margin, 10, 56, 12)
        self.set_font(FAMILY, "", 8)
        self.set_xy(self.l_margin, 23)
        self.cell(0, 4, self.code)
        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.6)
        self.line(self.l_margin, 31, self.w - self.r_margin, 31)
        self.set_line_width(0.2)
        self.image(str(FLAG), x=self.l_margin, y=36, w=17)
        self.set_font(FAMILY, "", 16)
        self.set_xy(self.l_margin + 22, 35)
        self.cell(0, 8, "Service", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_x(self.l_margin + 22)
        self.cell(0, 8, "Canada")
        self.set_font(FAMILY, "B", 11.5)
        self.set_xy(self.l_margin, 55)
        self.cell(0, 6, f"LABOUR MARKET IMPACT ASSESSMENT FOR SMT# {self.lmia}",
                  align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FAMILY, "", 9.5)
        self.cell(0, 6, "ANNEXA", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_line_width(0.6)
        self.line(self.l_margin, self.get_y() + 1.5, self.w - self.r_margin,
                  self.get_y() + 1.5)
        self.set_line_width(0.2)
        self.set_y(self.get_y() + 9)
        self.set_font(FAMILY, "", 9)

    def footer(self):
        self.set_y(-20)
        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.6)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.set_line_width(0.2)
        self.set_font(FAMILY, "", 7)
        self.set_text_color(50, 50, 50)
        self.set_y(-14)
        self.cell(0, 4, self.foot_code, align="L")
        self.set_y(-14)
        self.cell(0, 4, f"Page {self.page_no()} of {self.PAGES}", align="C")
        self.image(str(FLAG), x=self.w - self.r_margin - 22, y=self.h - 17, w=6)
        self.set_y(-14)
        self.set_font(FAMILY, "B", 8)
        self.cell(0, 4, "Canada", align="R")
        self.set_text_color(0, 0, 0)

    def _barcode(self, x: float, y: float, w: float, h: float):
        rng = random.Random(self.code)
        self.set_fill_color(0, 0, 0)
        cx = x
        while cx < x + w - 0.5:
            bw = rng.choice((0.26, 0.26, 0.44, 0.7))
            cx_end = min(cx + bw, x + w)
            self.rect(cx, y, cx_end - cx, h, style="F")
            cx = cx_end + rng.choice((0.28, 0.46, 0.62))

    def _qr(self, x: float, y: float, size: float):
        rng = random.Random(self.code + "qr")
        n = 21
        m = size / n
        self.set_fill_color(0, 0, 0)
        for r in range(n):
            for c in range(n):
                if rng.random() < 0.46:
                    self.rect(x + c * m, y + r * m, m, m, style="F")
        for ox, oy in ((0, 0), (n - 7, 0), (0, n - 7)):
            self.rect(x + ox * m, y + oy * m, 7 * m, 7 * m, style="F")
            self.set_fill_color(255, 255, 255)
            self.rect(x + (ox + 1) * m, y + (oy + 1) * m, 5 * m, 5 * m, style="F")
            self.set_fill_color(0, 0, 0)
            self.rect(x + (ox + 2) * m, y + (oy + 2) * m, 3 * m, 3 * m, style="F")

    def pair(self, label: str, value: str, lw: float = 44):
        self.set_font(FAMILY, "", 8.5)
        self.cell(lw, 5.4, label)
        x = self.get_x()
        self.multi_cell(self.w - self.r_margin - x, 5.4, value,
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def head(self, text: str):
        self.set_font(FAMILY, "B", 9.5)
        self.cell(0, 5.6, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


# ---------------------------------------------------------------- documents

def create_job_offer(v: dict, day: date, start_text: str) -> None:
    """The employer's own letter. No agency furniture anywhere on the sheet."""
    d = out_dir(v)
    pdf = Doc("Job Offer Letter", letterhead=False, plain=True)
    pdf.ref = v["app_ref"]
    pdf.rev = int(v.get("revision", 1))
    pdf.set_margins(24, 20, 24)
    pdf.set_auto_page_break(True, 22)
    pdf.add_page()

    body_w = pdf.w - pdf.l_margin - pdf.r_margin

    def text(t: str, size: float = 10.5, h: float = 5.6) -> None:
        pdf.set_font(FAMILY, "", size)
        pdf.multi_cell(body_w, h, t, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def head(t: str) -> None:
        pdf.ln(3)
        pdf.set_font(FAMILY, "B", 10.5)
        pdf.cell(body_w, 6, t, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(1)

    def bullet(t: str) -> None:
        pdf.set_x(pdf.l_margin + 6)
        text(f"\u2022  {t}")
        pdf.ln(1.4)

    def numbered(n: int, t: str) -> None:
        pdf.set_x(pdf.l_margin + 6)
        text(f"{n}.  {t}")
        pdf.ln(1.4)

    # Masthead: the employer's mark beside their own number and contact line.
    top = pdf.get_y()
    mark_w = 14
    col = mark_w + 5
    pdf.image(str(EMPLOYER_LOGO), x=pdf.l_margin, y=top, w=mark_w)

    pdf.set_xy(pdf.l_margin + col, top)
    pdf.set_font(FAMILY, "B", 11)
    pdf.cell(body_w - col, 5.5, f"{CRA_BN} - {EMPLOYER}",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3.5)
    pdf.set_font(FAMILY, "", 8)
    pdf.set_text_color(96, 96, 96)
    pdf.set_x(pdf.l_margin + col)
    pdf.multi_cell(body_w - col, 4.2,
                   f"{EMPLOYER_EMAIL}  |  {EMPLOYER_STREET}  |  {EMPLOYER_TEL}",
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)
    # Clear the mark before the letter proper starts, whichever is taller.
    pdf.set_y(max(pdf.get_y(), top + mark_w + 2))
    pdf.ln(11)

    text(day.strftime("%B %d, %Y"))
    pdf.ln(8)

    text(f"Dear {v['name']},")
    pdf.ln(4)
    text(
        "We are pleased to extend this formal job offer for the position of Caregiver "
        f"(NOC 44101, TEER 4) with {EMPLOYER}. Your skills and dedication to providing "
        "compassionate care align with our mission to support residents in leading "
        "fulfilled lives."
    )

    head("Position Details")
    bullet("Position Title: Caregiver (NOC 44101, TEER 4)")
    bullet("Hourly Rate: CAD $25.00/hour")
    bullet("Working Hours: 8 hours per day, 40 hours per week")
    bullet("Overtime Compensation: Any hours worked beyond the standard 40 hours per "
           "week will be compensated as per applicable provincial labour laws.")
    bullet("Contract Term: 24 months, renewable")
    bullet("Work Location: Edmonton, Alberta, Canada")
    bullet(f"Start Date: {start_text}")
    bullet(f"LMIA Number: {v['lmia']}")

    head("Responsibilities")
    text("As a caregiver in our home, your primary responsibilities will include:")
    pdf.ln(1.5)
    numbered(1, "Assisting residents with daily living activities, such as bathing, "
                "dressing, grooming, and meal preparation.")
    numbered(2, "Providing emotional support and companionship to residents.")
    numbered(3, "Assisting with mobility and safe transfer, including repositioning "
                "and transfers to and from wheelchairs.")
    numbered(4, "Ensuring a safe and clean living environment for residents by "
                "performing light housekeeping tasks.")
    numbered(5, "Collaborating with family members, care staff, and other stakeholders "
                "to address resident needs.")
    numbered(6, "Documenting care activities and reporting any significant changes in "
                "resident health or behaviour.")

    head("Accommodation")
    text(
        "Accommodation is provided by the employer at no charge to the worker: shared "
        f"staff housing at {HOUSING}, utilities included, keys handed over on arrival. "
        "Rent is not deducted from your wage."
    )

    head("Important Information")
    text(
        "This offer is contingent upon your compliance with Immigration, Refugees, and "
        "Citizenship Canada (IRCC) requirements. This job offer does not constitute visa "
        "approval or guarantee work permit issuance. You are responsible for meeting the "
        "eligibility criteria and obtaining the necessary approvals from IRCC to work in "
        "Canada."
    )

    head("Fees")
    text(
        "The placement fee is paid by the employer and is not charged to you. Two stages "
        "are payable by the worker:"
    )
    pdf.ln(1.5)
    bullet(
        f"Stage 1, processing: PHP {STAGE1_LOCAL:,} (approx. CAD ${STAGE1_CAD}), due on "
        "acceptance - DMW filing, IRCC filing, notarisation, courier."
    )
    bullet(
        f"Stage 2, settlement funds: PHP {SETTLEMENT_LOCAL:,} (approx. CAD "
        f"${SETTLEMENT_CAD}), due at the biometrics stage - "
        + ", ".join(f"{label} CAD ${amount}" for label, amount in GOVERNMENT_ITEMS)
        + f", agency handling CAD ${HANDLING_CAD}. Converted at {RATE:.2f} on {RATE_DATE}."
    )
    text(
        f"Of stage 2, the government portion (PHP {GOVERNMENT_LOCAL:,}) is IRCC's own "
        "charge and is held and returned to you on arrival. Only the handling charge is "
        "retained. Both stages are refunded in full if the work permit is refused. The "
        "peso figures above are fixed and are not adjusted if the rate moves."
    )
    pdf.ln(1.5)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(body_w, 6, f"Total payable by the worker: PHP {FEE_LOCAL:,} "
                        f"(approx. CAD ${FEE_CAD})",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    head("Acceptance of Offer")
    text(
        "To confirm your acceptance of this offer, please sign and return a copy of this "
        f"letter by {(day + timedelta(days=OFFER_DAYS)).strftime('%B %d, %Y')}."
    )
    pdf.ln(3)
    text(
        "We look forward to having you join our team and contribute to the well-being of "
        "our residents. If you have any questions or require further information, please "
        f"do not hesitate to contact us at {EMPLOYER_EMAIL}."
    )

    # Keep the sign-off and the acceptance block whole.
    if pdf.get_y() > pdf.page_break_trigger - 60:
        pdf.add_page()
    pdf.ln(6)
    text("Sincerely,")
    pdf.image(str(SIG3), x=pdf.l_margin, y=pdf.get_y() + 1, w=46)
    pdf.ln(17)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(body_w, 5.5, EMPLOYER_SIGNER, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(FAMILY, "", 10.5)
    pdf.cell(body_w, 5.5, LMIA_CONTACT_TITLE.title(), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(body_w, 5.5, EMPLOYER, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    if pdf.get_y() > pdf.page_break_trigger - 44:
        pdf.add_page()
    pdf.ln(10)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(body_w, 6, "Acknowledgment and Acceptance", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)
    text(
        f"I, {v['name']} have read and understood the terms and conditions of this job "
        "offer. I accept the offer as stated above."
    )
    pdf.ln(8)
    text("Signature: " + "_" * 38)
    pdf.ln(6)
    text("Date: " + "_" * 42)

    pdf.output(d / f"{file_stem(v['name'])}-job-offer.pdf")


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


def create_lmia(v: dict, day: date) -> None:
    """Three-page Service Canada approval and positive opinion. Office only."""
    d = out_dir(v)
    rng = _seeded(v, "lmia_sheet")
    code = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(8))
    code += "".join(rng.choice("0123456789") for _ in range(7))
    employer_id = "".join(rng.choice("0123456789") for _ in range(6))
    third_id = "".join(rng.choice("0123456789") for _ in range(7))

    pdf = LmiaDoc(v["lmia"], code)
    pdf.ref = v["lmia"]

    received = f"{day:%Y-%m-%d}"
    expiry = day + timedelta(days=730)
    expiry_short = f"{expiry:%Y.%m.%d}"
    parts = v["name"].split()
    last, first = parts[-1], " ".join(parts[:-1]) or "-"
    filled = _seeded(v, "lmia_slots").randint(1, LMIA_POSITIONS)

    # ---- page 1: assessment details
    pdf.add_page()
    pdf.pair("System File Number:", code)
    pdf.pair("Service Canada Center:", SC_CENTRE)
    pdf.pair("Service Canada Officer:", SC_OFFICER)
    pdf.pair("Opinion Expiry Date:", f": {expiry_short}")
    pdf.body("*Please note that the Foreign Worker must apply to CIC for a work "
             "permit prior to this date", 8.5, 4.6)
    pdf.head("Employer Information")
    pdf.pair("Employer ID", f":{employer_id}**")
    pdf.pair("Employer Name", f": {EMPLOYER.upper()}")
    pdf.body('"Please take note of this number for future reference as this will help '
             "in the processing of any future foreign work er request.", 8.5, 4.6)
    pdf.head("Employee Contract(s)")
    pdf.pair("Contract Name", EMPLOYER.upper())
    pdf.head("Third Party Information")
    pdf.pair("Third Party ID", f":{third_id}****")
    pdf.pair("Third Party Company", f":{AGENCY}.")
    pdf.pair("Name of Representative", f": {SC_REP}")
    pdf.body('"Please take note of this number for future reference as this will help '
             "in the processing of any future foreign work er request.", 8.5, 4.6)
    pdf.head("Workers Information")
    pdf.ln(1)

    w = 44
    pdf.set_font(FAMILY, "", 8.5)
    for label in ("Last Name", "First Name", "Passport"):
        pdf.cell(w, 5.4, label)
    pdf.ln(5.4)
    pdf.set_font(FAMILY, "B", 8.5)
    for value in (last.upper(), first.upper(), v["passport"]):
        pdf.cell(w, 5.4, value[:22])
    pdf.ln(6)

    pdf.set_font(FAMILY, "", 8.5)
    pdf.pair("Nationality", "Filipino")
    pdf.head("Job Information")
    pdf.pair("NOC Code", "44101")
    pdf.pair("Job of position", "Caregiver [As require by the Employer]")
    pdf.pair("Level of Education", "Secondary school")
    pdf.pair("Language Requirements", "English")
    pdf.pair("     Oral", "English")
    pdf.pair("     Written", "English")
    pdf.pair("Regulatory Body", "This occupation is not regulated")
    pdf.pair("Duration Of Employment", "2 Year(s)")
    pdf.pair("Wages", "Canadian $25.00 Hourly")
    pdf.pair("Benefits", "As per provincial standards")
    pdf.pair("Hours of work", "40 Hour(s) per Week")
    pdf.ln(1)
    pdf.pair("Location(s) of Employment", f"{LMIA_ADDRESS}, {LMIA_CITY}")
    pdf.ln(2)
    pdf.body("Annex Foot note: This confirmation is valid only inside Canada", 8.5, 4.6)
    pdf.body(f"Find NOC code: {NOC_URL}", 8.5, 4.6)

    # ---- page 2: positive opinion letter
    pdf.add_page()
    pdf.set_font(FAMILY, "", 8.5)
    for line in ("Services Canada", SC_OFFICE, SC_OFFICE_ADDRESS):
        pdf.cell(0, 4.5, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)
    pdf.cell(0, 4.5, f"{day:%Y-%m-%d}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)
    for line in (EMPLOYER.upper(), LMIA_ADDRESS, LMIA_CITY):
        pdf.cell(0, 4.5, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    qr = 42
    pdf._qr(pdf.w - pdf.r_margin - qr, 72, qr)
    pdf.set_xy(pdf.w - pdf.r_margin - qr, 72 + qr + 2)
    pdf.cell(qr, 4, "Application#", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_x(pdf.w - pdf.r_margin - qr)
    pdf.cell(qr, 4, f"Job# {received}", align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_y(136)
    pdf.body(f"Dear {v['name'].upper()}", 8.5, 4.4)
    pdf.body(
        "This is to inform you that Employment and Social Development Canada (ESDC) "
        f"has determined that your application for a Labour Market Impact Assessment "
        f"(LMIA) received on {received} meets the requirement of the Temporary Foreign "
        "Worker Program (TFWP).", 8.5, 4.4
    )
    pdf.body(
        "This positive opinion is based on the information and supporting documentation, "
        "you provided in the context of your application. It is subject, not ably, to "
        "your compliance with legal requirements related to the employment of the "
        "foreign worker. These requirements include, but are not limited to, all "
        "workers in Canada being:", 8.5, 4.4
    )
    pdf.bullet("Protected by relevant labour and employment laws;")
    pdf.bullet("Entitled to work in a safe work place where there is protected and")
    pdf.bullet("Able to file complaint with the federal, provincial, or territorial "
               "department responsible for employment standards, if they are not being "
               "provided with the proper wages and working conditions.")
    pdf.set_font(FAMILY, "", 8.5)
    pdf.set_x(pdf.l_margin + 6)
    pdf.multi_cell(pdf.w - pdf.l_margin - pdf.r_margin - 6, 4.4,
                   f"For information on employment standards, visit {STANDARDS_URL}",
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)
    pdf.body(
        "The Foreign worker requires a copy of this LMO and Annex A to apply to "
        "Citizenship and Immigration Canada (CIC) for their work permit, and must "
        "apply prior to the LMO expiry date stated in Annexes. CIC will also need the "
        "foreign worker to submit a copy of the employment contract (if applicable to "
        "the foreign stream), signed by the employer and the foreign worker, prior to "
        "issuing a work permit. An LMO does not authorize the foreign worker(s) to "
        "enter, remain or work in Canada, it is only one of CIC's requirements to "
        "determine whether to issuing a work permit.", 8.5, 4.4
    )
    pdf.body(
        "Please note that If a work permit is issued to that foreign worker on the "
        "basis of this opinion, you are required to comply with the conditions site "
        "out in the Immigration and Refugee Protection Regulation (IRPR) and out lined "
        "in this LMIA letter and annexes. In accordance with the provisions of the "
        "IRPR, ESDC may conduct an inspection to verify your compliance with these "
        "conditions. Your future to comply, unless justified, can result in your name "
        "being added to an eligibility list and in your ability to access the TFWP for "
        "five years.", 8.5, 4.4
    )
    pdf.body(
        "In addition, any documents that relate to your compliance with the "
        "above-mentioned conditions must be retained for a period of five years from "
        "the first day of the period of employment for which the work permit is "
        "issued, ESDC may required production of these document to verify compliance "
        "with these conditions. You should contact to the appropriate Service Canada "
        "Center, and each affected foreign worker, if you decided to cancel your offer "
        "employment prior to the entry of the foreign worker to Canada, or if you no "
        "longer hiring a foreign worker.", 8.5, 4.4
    )

    # ---- page 3: revocation, suspension, how to apply, signature
    pdf.add_page()
    pdf.body("Finally, note that this opinion may be revoked if", 8.5, 4.6)
    pdf.body(
        "(a) New information becomes available after the opinion is provide indicating "
        "that the employment of the foreign worker under the work permit is having, or "
        "will have a significant negative effect on the labour market in Canada.",
        8.5, 4.6
    )
    pdf.body(
        "(b) You are the group of employments of which you are a part, provide false, "
        "misleading, or inaccurate information in the context of the request for the "
        "LMIA.", 8.5, 4.6
    )
    pdf.body("(c)   Your name has been added to the list referred to in subsection "
             "209.91(3) of the IRPR.", 8.5, 4.6)
    pdf.body("This LMIA may also be suspended if:", 8.5, 4.6)
    pdf.body(
        "(a) New information becomes available after the time that the opinion is "
        "provided that, if known before, would have led to a different opinion;",
        8.5, 4.6
    )
    pdf.body(
        "(b) There is reasonable ground to suspects that you're the group of employers "
        "of which you are a part, provide false, misleading, or inaccurate information "
        "in the context of the request for the LMIA.", 8.5, 4.6
    )
    pdf.body("(c)   Your name has been added to the list referred to in subsection "
             "209.91(3) of the IRPR.", 8.5, 4.6)
    pdf.body("There are reasonable group to suspect that you are not complying with "
             "the conditions set out in IRPR.", 8.5, 4.6)
    pdf.body("HOW TO APPLY FOR A WORK PERMIT - INFORMATION FOR FOREIGN WORKER",
             8.5, 4.6)
    pdf.body(
        "In order to you work legally in Canada, most foreign workers must apply for, "
        "and receive, a work permit from CIC To obtain information on who requires a "
        "work permit, how and where to apply for a work permit, and to download a work "
        f"permit Application Kit, please visit: {CIC_URL}. In Canada, you may contact "
        "the CIC call center at 1-437-800-0285", 8.5, 4.6
    )
    pdf.body(f"For Further information on the TWFP, please visit: {TWFP_URL}", 8.5, 4.6)
    pdf.ln(4)
    pdf.set_font(FAMILY, "", 8.5)
    pdf.cell(0, 4.6, f"Sincerely, {SC_OFFICER.title()}", new_x=XPos.LMARGIN,
             new_y=YPos.NEXT)
    y = pdf.get_y() + 1
    pdf.image(str(SIG2), x=pdf.l_margin + 1, y=y, w=40)
    pdf.ln(15)
    pdf.cell(0, 4.6, SC_OFFICER_ROLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)
    pdf.cell(0, 4.6, TWFP_URL, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.output(d / f"{file_stem(v['name'])}-LMIA.pdf")


def create_lmia_annex(v: dict, day: date) -> None:
    """ESDC annexes A and B, English, on the employer's own filed particulars."""
    d = out_dir(v)
    pdf = GovDoc(v["lmia"], "LMIA Annex A and B")
    pdf.ref = v["lmia"]
    pdf.page_labels = {1: "Page 4 of 12", 2: "Page 5 of 12"}
    expiry = day + timedelta(days=730)
    parts = v["name"].split()
    last, first = parts[-1], " ".join(parts[:-1]) or "-"

    # ---- annex A: employment details
    pdf.add_page()
    pdf.h1("ANNEX A", 10)
    pdf.h1("EMPLOYMENT DETAILS", 10)
    pdf.pair("LMIA Stream:", "Caregiver")
    pdf.pair("LMIA Expiry Date:", f"{expiry:%Y-%m-%d}")
    pdf.ln(2)
    pdf.body("*The foreign worker must apply to IRCC for a work permit prior to "
             "this date.")
    pdf.ln(2)
    pdf.head("EMPLOYER INFORMATION")
    pdf.ln(1)
    pdf.pair("Legal Business Name:", EMPLOYER.upper())
    pdf.pair("Employer Business Address:", f"{LMIA_ADDRESS} {LMIA_CITY}")
    pdf.ln(2)
    pdf.head("EMPLOYER CONTACT(S)")
    pdf.ln(1)
    pdf.pair("Contact Name:", LMIA_CONTACT)
    pdf.pair("Phone Number:", LMIA_CONTACT_TEL)
    pdf.pair("Other Phone Number:", "N/A")
    pdf.ln(2)
    pdf.head("THIRD PARTY INFORMATION")
    pdf.ln(1)
    pdf.pair("Third Party ID:", "N/A")
    pdf.pair("Third Party Legal Business Name:", "N/A")
    pdf.ln(2)
    pdf.head("JOB INFORMATION")
    pdf.ln(1)
    pdf.pair("NOC Code and Title:", LMIA_NOC)
    pdf.pair("Job Title:", "2021 NOC 44101 Caregiver")
    pdf.pair("Number of Positions:", str(LMIA_POSITIONS))
    pdf.pair("Education Requirements:", "Secondary school")
    pdf.pair("Verbal Language Requirements:", "English")
    pdf.pair("Written Language Requirements:", "English")
    pdf.pair("Duration of Employment:", "2 Year(s)")
    pdf.pair("Wage:", LMIA_WAGE)
    pdf.ln(2)
    pdf.head("LOCATION OF EMPLOYMENT")
    pdf.ln(1)
    pdf.pair("Business Name of Employment Location:", EMPLOYER.upper())
    pdf.pair("Address of Employment Location:", f"{LMIA_ADDRESS} {LMIA_CITY}")
    pdf.pair("Primary Work Location:", "Yes")

    # ---- annex B: worker names
    pdf.add_page()
    pdf.h1("ANNEX B", 10)
    pdf.h1("FOREIGN WORKER NAMES", 10)
    notice = (
        "Important. Do not forward this annex to the foreign worker(s). Annex B is "
        "intended for employer records only and is not required for the purposes of "
        "applying for a work permit. The foreign worker only requires the LMIA "
        f"confirmation letter and Annex A, which states the LMIA number: {v['lmia']}."
    )
    pdf.set_draw_color(130, 130, 130)
    pdf.set_font(FAMILY, "", 8.5)
    pdf.multi_cell(0, 4.6, notice, border=1, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(8)
    pdf.set_font(FAMILY, "B", 9)
    pdf.cell(0, 6, "TEMPORARY FOREIGN WORKER INFORMATION", align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(5)
    pdf.set_font(FAMILY, "B", 8)
    pdf.cell(62, 7, "FIRST NAME", border=1, align="C")
    pdf.cell(62, 7, "LAST NAME", border=1, align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(FAMILY, "", 9)
    pdf.cell(62, 8, first.upper(), border=1, align="C")
    pdf.cell(62, 8, last.upper(), border=1, align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(6)
    pdf.body(f"As of {day:%Y-%m-%d} (01) of ({LMIA_POSITIONS}) positions filled")

    pdf.output(d / f"{file_stem(v['name'])}-LMIA-annex.pdf")


def create_roster(apps: list[dict]) -> None:
    """Public numbered roster. Always ROSTER_MAX lines so open slots stay visible."""
    rows = roster(apps)
    pdf = Doc("Applicants")
    pdf.ref = "ROSTER"
    pdf.add_page()
    pdf.h1("APPLICANTS", 13)

    # 160 mm total, inside the 170 mm text block, so no cell can tip past the
    # right margin even if the font metrics change.
    widths = (10, 62, 12, 42, 34)
    heads = ("#", "NAME", "AGE", "CITY", "STATUS")
    aligns = ("C", "L", "C", "L", "C")
    row_h = 4.6

    def table_head() -> None:
        pdf.set_font(FAMILY, "B", 8)
        pdf.set_fill_color(NAVY[0], NAVY[1], NAVY[2])
        pdf.set_text_color(255, 255, 255)
        pdf.set_draw_color(190, 196, 208)
        for w, label, align in zip(widths, heads, aligns):
            pdf.cell(w, 6, label, border=1, fill=True, align=align)
        pdf.ln(6)
        pdf.set_text_color(0, 0, 0)
        pdf.set_font(FAMILY, "", 8.5)

    table_head()

    for i in range(1, ROSTER_MAX + 1):
        # Break before the row, not inside it, and reprint the column heads.
        if pdf.get_y() + row_h > pdf.page_break_trigger:
            pdf.add_page()
            pdf.set_text_color(0, 0, 0)
            table_head()

        v = rows[i - 1] if i <= len(rows) else None
        if i % 2 == 0:
            pdf.set_fill_color(240, 242, 246)
        else:
            pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(214, 220, 230)

        pdf.cell(widths[0], row_h, f"{i:02d}", border=1, fill=True, align="C")
        pdf.cell(widths[1], row_h, v["name"][:34] if v else "", border=1, fill=True)
        pdf.cell(widths[2], row_h, str(v["age"]) if v else "", border=1, fill=True, align="C")
        pdf.cell(widths[3], row_h, v["city"][:22] if v else "", border=1, fill=True)

        if v:
            label = status(v)
            ink = GREEN if label == "APPROVED" else MUTED
            pdf.set_font(FAMILY, "B", 7.5)
            pdf.set_text_color(ink[0], ink[1], ink[2])
            # new_x/new_y here is what ends the row and returns to the margin.
            pdf.cell(widths[4], row_h, label, border=1, fill=True, align="C",
                     new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font(FAMILY, "", 8.5)
            pdf.set_text_color(0, 0, 0)
        else:
            pdf.cell(widths[4], row_h, "", border=1, fill=True,
                     new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.output(OUT_DIR / "approved.pdf")

DOCS = [
    ("Job offer letter", "1_job_offer.pdf", 1),
    ("Payment receipt", "2_receipt.pdf", 2),
    ("Pre-approval notice", "3_preapproval.pdf", 3),
    ("Approval and port of entry letter", "4_approval.pdf", 4),
    ("Itinerary and e-ticket", "5_itinerary.pdf", 4),
    ("Arrival and pickup instructions", "6_arrival.pdf", 4),
]

# Office-held documents. Not in DOCS, so the worker's own list never shows them.
OFFICE_DOCS = [
    ("LMIA approval and positive opinion letter", "7_lmia.pdf", 1),
    ("LMIA annex A and B (employment details, worker names)", "8_lmia_annex.pdf", 1),
]

# Names used before the offer, the LMIA and its annex carried the applicant.
LEGACY_NAMES = ("1_job_offer.pdf", "7_lmia.pdf", "8_lmia_annex.pdf")

STAGE_MAX = max(need for _, _, need in DOCS)


def released(v: dict) -> list[tuple[str, Path]]:
    stage = int(v.get("stage", 1))
    return [(label, doc_path(v, fname)) for label, fname, need in DOCS if need <= stage]


def sweep(v: dict) -> None:
    """Delete anything above the current stage so a regression can't leak."""
    stage = int(v.get("stage", 1))
    d = OUT_DIR / folder(v)
    if not d.exists():
        return
    for _, fname, need in DOCS + OFFICE_DOCS:
        p = doc_path(v, fname)
        if need > stage and p.exists():
            p.unlink()
    for legacy in LEGACY_NAMES:
        (d / legacy).unlink(missing_ok=True)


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
.btn.s{border:1px solid #b9c2d4;color:#12203a;background:#fff}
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
table.tbl{width:100%;border-collapse:collapse;margin-top:1.4rem;font-size:.95rem}
table.tbl th{font-size:.72rem;letter-spacing:.1em;text-transform:uppercase;
color:#8a94a8;text-align:left;font-weight:600;padding:.5rem .6rem;
border-bottom:2px solid #12203a}
table.tbl td{padding:.55rem .6rem;border-bottom:1px solid #eef1f6}
table.tbl tr:nth-child(even) td{background:#fafbfd}
table.tbl .no{width:3.2rem;color:#8a94a8;font-variant-numeric:tabular-nums;
font-size:.85rem}
table.tbl .num{width:4rem;color:#6b7690}
table.tbl tr.empty .no{color:#c3cad8}
.dl{display:flex;gap:.8rem;flex-wrap:wrap;align-items:center;margin-top:1.3rem}
footer.site{background:#f5f7fb;color:#6b7690;font-size:.82rem;padding:2rem 0}
footer.site strong{color:#12203a}
@media(max-width:620px){
 h1{font-size:1.7rem}
 table.tbl .city{display:none}
 header.site nav a{margin-left:0;margin-right:1rem}
}
"""

PAGE_CSS = BASE_CSS + """
body{background:#eef1f7}
.shell{max-width:800px;margin:0 auto;padding:2.2rem 1.1rem 4rem;
display:grid;gap:1rem}
.panel{background:#fff;border:1px solid #e2e7f0;border-radius:16px;
box-shadow:0 1px 2px rgba(15,27,48,.05),0 18px 40px -28px rgba(15,27,48,.45);
padding:1.7rem 1.8rem}
.chip{display:inline-block;font:600 .68rem/1.9 system-ui;letter-spacing:.14em;
text-transform:uppercase;color:#4a5b7c;background:#eef1f8;border-radius:99px;
padding:0 .7rem;margin-bottom:.7rem}
.head{display:flex;gap:1rem;justify-content:space-between;align-items:flex-start;
flex-wrap:wrap}
h1{font-size:1.85rem;margin:0 0 .35rem}
h2{font-size:1.05rem;margin:0 0 .3rem}
.muted{color:#67748d;font-size:.92rem;margin:0}
.badge{font-size:.68rem;letter-spacing:.14em;font-weight:700;padding:.42rem .75rem;
border-radius:99px;white-space:nowrap;display:inline-block}
.badge.q{background:#eef1f8;color:#3c4c78}
.badge.a{background:#e6f5ec;color:#0d6b3a}
.badge.x{background:#fdecef;color:#b3142f}
.doclist{list-style:none;padding:0;margin:1.1rem 0 0;display:grid;gap:.55rem}
.doclist li{display:flex;align-items:center;gap:.85rem;border:1px solid #e6eaf2;
border-radius:11px;padding:.8rem 1rem;transition:.15s}
.doclist li:hover{border-color:#b9c6dd;transform:translateY(-1px);
box-shadow:0 8px 18px -12px rgba(15,27,48,.5)}
.doclist a{font-weight:600;font-size:.95rem;color:#12203a}
.doclist a:hover{text-decoration:none;color:#1b4f9c}
.doclist .n{margin-left:auto;font:600 .7rem/1 ui-monospace,monospace;
letter-spacing:.06em;color:#8b97ad;background:#f3f5f9;border-radius:5px;
padding:.32rem .45rem}
.ident{display:flex;gap:.9rem;align-items:center;flex-wrap:wrap}
.avatar{width:64px;height:64px;flex:0 0 64px;border-radius:50%;background:#eef1f8;
border:1px solid #dfe5f0;display:grid;place-items:center}
.avatar svg{width:34px;height:34px;fill:none;stroke:#93a1b8;stroke-width:3.2;
stroke-linecap:round}
.verify{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
gap:.28rem}
.verify li{font-size:.76rem;font-weight:600;color:#0d6b3a;display:flex;
align-items:center;gap:.35rem}
.verify li::before{content:"\\2713";display:grid;place-items:center;
width:.95rem;height:.95rem;border-radius:50%;background:#e6f5ec;font-size:.6rem}
.appref{display:inline-block;margin-top:1.1rem}
.office{border-style:dashed;border-color:#cdd6e6;background:#fbfcfe}
.btn.danger{background:#c8102e;color:#fff;border:1px solid #c8102e}
.btn.danger:hover{background:#a80d26;text-decoration:none}
.btn.danger[disabled]{background:#f3d6db;border-color:#f3d6db;color:#8a2233}
.btn.danger[disabled]:hover{background:#f3d6db}
#cancel{margin-top:1.1rem}
#f,#ogate{display:flex;gap:.55rem;flex-wrap:wrap;margin-top:1rem;max-width:24rem}
#f input,#ogate input{flex:1;min-width:11rem;padding:.68rem .8rem;
border:1px solid #cdd6e6;border-radius:9px;font:inherit;font-size:.95rem}
#f input:focus,#ogate input:focus{outline:2px solid #1b4f9c;outline-offset:1px}
.err{font-size:.86rem;color:#b3142f;min-height:1.2rem;margin:.6rem 0 0}
.modal{position:fixed;inset:0;background:rgba(12,20,36,.5);
backdrop-filter:blur(3px);display:grid;place-items:center;padding:1.2rem;z-index:50}
.modal[hidden]{display:none}
.mcard{background:#fff;border-radius:16px;max-width:26rem;padding:1.6rem;
box-shadow:0 30px 60px -30px rgba(0,0,0,.6)}
.mcard h3{margin:0 0 .5rem;font-size:1.15rem}
.mcard p{font-size:.92rem;color:#3b4a68;margin:0 0 .7rem}
.mcard code{font:600 .8rem/1.6 ui-monospace,monospace;background:#f3f5f9;
padding:.15rem .35rem;border-radius:4px;display:inline-block}
.mact{display:flex;gap:.55rem;justify-content:flex-end;margin-top:1.1rem}
.cmd{display:block;font:600 .78rem/1.7 ui-monospace,monospace;background:#0f1b30;
color:#dbe6ff;padding:.6rem .8rem;border-radius:8px;margin-top:.9rem;
overflow-wrap:anywhere}
"""

# The roster page reuses the gate look without pulling in the profile styles.
GATE_CSS = """
#gate{max-width:24rem;margin:2.4rem auto;border:1px solid #e2e7f0;border-radius:14px;
padding:1.6rem 1.7rem;background:#fff;
box-shadow:0 18px 40px -28px rgba(15,27,48,.45)}
#gate h2{font-size:1.35rem;margin:0}
#f{display:flex;gap:.55rem;flex-wrap:wrap;margin-top:1rem}
#f input{flex:1;min-width:10rem;padding:.68rem .8rem;border:1px solid #cdd6e6;
border-radius:9px;font:inherit;font-size:.95rem}
#f input:focus{outline:2px solid #1b4f9c;outline-offset:1px}
.err{font-size:.86rem;color:#b3142f;min-height:1.2rem;margin:.6rem 0 0}
"""


def write_applicant_page(v: dict) -> None:
    d = OUT_DIR / folder(v)
    stage = int(v.get("stage", 1))
    archived = bool(v.get("archived"))
    label = "CANCELLED" if archived else status(v)
    badge = "x" if archived else ("a" if label == "APPROVED" else "q")
    key = b64encode(v["password"].encode()).decode()
    okey = b64encode(OFFICE_PASSWORD.encode()).decode()
    jname = json.dumps(v["name"])
    links = "".join(
        f'<li><a href="{p.name}">{escape(title)}</a>'
        f'<span class="n">stage {need} of {STAGE_MAX}</span></li>'
        for title, p, need in
        [(t, doc_path(v, f), n) for t, f, n in DOCS if n <= stage]
        if p.exists()
    )
    office_links = "".join(
        f'<li><a href="{p.name}">{escape(title)}</a><span class="n">office</span></li>'
        for title, p, _ in [(t, doc_path(v, f), n) for t, f, n in OFFICE_DOCS]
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
</div></header>
<div class="shell">
<div id="gate" class="panel">
<span class="chip">Private file</span>
<h1>Password required</h1>
<form id="f"><input id="pw" type="password" placeholder="Insert password"
autocomplete="off" autofocus>
<button class="btn p" type="submit">Open</button></form>
<p class="err" id="err"></p>
</div>
<div id="body" hidden>
<div class="panel">
<div class="head">
<div class="ident">
<div class="avatar" aria-hidden="true">
<svg viewBox="0 0 64 64"><circle cx="32" cy="23" r="11"/>
<path d="M11 57c0-11.5 9.4-18 21-18s21 6.5 21 18"/></svg>
</div>
<ul class="verify">
<li>Passport verified</li>
<li>Birth certificate verified</li>
</ul>
</div>
<span class="badge {badge}">{label}</span>
</div>
<span class="chip appref">Application {escape(v["app_ref"])}</span>
<h1>{escape(v["name"])}</h1>
<p class="muted">{escape(v["city"])} · age {v["age"]} · passport {escape(v["passport"])}</p>
</div>
<div class="panel">
<h2>Released documents</h2>
<p class="muted">Only the stages reached so far are listed. Later documents appear
here as they are cleared. Balance and remaining steps are stated in each document.</p>
<ul class="doclist">{links}</ul>
<p class="note">Retain your PDFs for your records. Do not share this page.</p>
</div>
<div class="panel office">
<span class="chip">Office only</span>
<h2>LMIA File</h2>
<p class="muted">The office holds this password. The LMIA file, its annexes and the
roster sit behind it. The roster asks for its own password.</p>
<form id="ogate"><input id="opw" type="password" placeholder="Insert password"
autocomplete="off">
<button class="btn p" type="submit">Unlock</button></form>
<p class="err" id="oerr"></p>
<div id="obody" hidden>
<ul class="doclist">{office_links}<li><a href="../applicants.html">Roster
(page)</a><span class="n">HTML</span></li>
<li><a href="../approved.pdf">Roster (PDF)</a><span class="n">PDF</span></li></ul>
<p class="note">Roster access has its own password, separate from this one.</p>
<button class="btn danger" id="cancel" type="button">Cancel applicant</button>
<span class="cmd" id="cmd" hidden></span>
</div>
</div>
</div>
<footer class="site"><div class="wrap">
<strong>{AGENCY}</strong> · {LICENSE} · {ADDRESS} · {TEL}
</div></footer>
<div class="modal" id="modal" hidden>
<div class="mcard" role="dialog" aria-modal="true" aria-labelledby="mt">
<h3 id="mt">Cancel this applicant?</h3>
<p><strong>{escape(v["name"])}</strong> comes off the roster and off the roster PDF
on the next rebuild. The page, the password and every document are kept, so
nothing is lost.</p>
<p class="muted">Undo with
<code>python generate.py --restore "{escape(v["name"])}"</code></p>
<div class="mact">
<button class="btn s" id="keep" type="button">Keep</button>
<button class="btn danger" id="confirm" type="button">Cancel applicant</button>
</div>
</div>
</div>
<script>
const K="{key}", O="{okey}", S="pw:{escape(v["app_ref"])}",
      SO="off:{escape(v["app_ref"])}", NAME={jname};
const g=document.getElementById("gate"), b=document.getElementById("body"),
      e=document.getElementById("err"), og=document.getElementById("ogate"),
      ob=document.getElementById("obody"), oe=document.getElementById("oerr");
function show(){{g.hidden=true;b.hidden=false;}}
function showOffice(){{og.hidden=true;ob.hidden=false;}}
document.getElementById("f").addEventListener("submit",function(ev){{
  ev.preventDefault();
  let ok=false;
  try{{ok=btoa(document.getElementById("pw").value.trim())===K;}}catch(_){{}}
  if(ok){{sessionStorage.setItem(S,"1");show();}}
  else{{e.textContent="Wrong password. Try again.";}}
}});
og.addEventListener("submit",function(ev){{
  ev.preventDefault();
  let ok=false;
  try{{ok=btoa(document.getElementById("opw").value.trim())===O;}}catch(_){{}}
  if(ok){{sessionStorage.setItem(SO,"1");showOffice();}}
  else{{oe.textContent="Wrong office password.";}}
}});
if(sessionStorage.getItem(S))show();
if(sessionStorage.getItem(SO))showOffice();
const m=document.getElementById("modal"), cb=document.getElementById("cancel");
cb.addEventListener("click",function(){{m.hidden=false;}});
document.getElementById("keep").addEventListener("click",function(){{m.hidden=true;}});
m.addEventListener("click",function(ev){{if(ev.target===m)m.hidden=true;}});
document.addEventListener("keydown",function(ev){{
  if(ev.key==="Escape")m.hidden=true;
}});
document.getElementById("confirm").addEventListener("click",async function(){{
  m.hidden=true;
  const cmd='python generate.py --cancel "'+NAME+'"';
  const out=document.getElementById("cmd");
  out.textContent=cmd; out.hidden=false;
  cb.textContent="Cancelled - command ready";
  cb.disabled=true;
  try{{await navigator.clipboard.writeText(cmd);out.textContent=cmd+"  (copied)";}}catch(_){{}}
}});
</script>""",
        encoding="utf-8",
    )


def write_applicants(apps: list[dict]) -> None:
    rows = roster(apps)
    okey = b64encode(ROSTER_PASSWORD.encode()).decode()
    body = []
    for i in range(1, ROSTER_MAX + 1):
        v = rows[i - 1] if i <= len(rows) else None
        if v:
            body.append(
                f'<tr><td class="no">{i:02d}</td>'
                f'<td><a href="{folder(v)}/">{escape(v["name"])}</a></td>'
                f'<td class="num">{v["age"]}</td>'
                f'<td class="city">{escape(v["city"])}</td></tr>')
        else:
            body.append(f'<tr class="empty"><td class="no">{i:02d}</td>'
                        f'<td></td><td class="num"></td><td class="city"></td></tr>')

    page = f"""<!doctype html><meta charset="utf-8">
<meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Roster - {AGENCY}</title><style>{BASE_CSS}{GATE_CSS}</style>
<header class="site"><div class="wrap">
<a class="brand" href="index.html">{AGENCY.upper()}<small>{LICENSE} · Manila</small></a>
<nav><a href="index.html">Home</a><a href="index.html#offer">The offer</a>
<a href="index.html#process">Process</a><a href="index.html#fees">Fees</a></nav>
</div></header>
<div class="wrap">
<div id="gate">
<p class="kicker">Roster access</p>
<h2>Roster</h2>
<form id="f"><input id="pw" type="password" placeholder="Insert roster password"
autocomplete="off" autofocus>
<button class="btn p" type="submit">Open</button></form>
<p class="err" id="err"></p>
</div>
<div id="body" hidden>
<section>
<p class="kicker">Roster · {ROSTER_MAX} of {SLOTS_TOTAL} slots</p>
<h2>Applicants</h2>
<div class="dl">
<a class="btn p" href="approved.pdf">Download the roster (PDF, 1-{ROSTER_MAX})</a>
<a class="btn s" href="approved.pdf">Open in browser</a>
</div>
<table class="tbl">
<thead><tr><th class="no">#</th><th>Name</th><th class="num">Age</th>
<th class="city">City</th></tr></thead>
<tbody>{"".join(body)}</tbody>
</table>
<p class="note">Individual pages need the password issued to that applicant. The
PDF link above opens directly once you are in.</p>
</section>
</div>
</div>
<footer class="site"><div class="wrap">
<strong>{AGENCY}</strong> · {LICENSE} · {ADDRESS} · {TEL}<br>
Hiring employer: {EMPLOYER}, Edmonton, Alberta.
</div></footer>
<script>
const O="{okey}", S="roster";
const g=document.getElementById("gate"), b=document.getElementById("body"),
      e=document.getElementById("err");
function show(){{g.hidden=true;b.hidden=false;}}
document.getElementById("f").addEventListener("submit",function(ev){{
  ev.preventDefault();
  let ok=false;
  try{{ok=btoa(document.getElementById("pw").value.trim())===O;}}catch(_){{}}
  if(ok){{sessionStorage.setItem(S,"1");show();}}
  else{{e.textContent="Wrong roster password.";}}
}});
if(sessionStorage.getItem(S))show();
</script>"""
    (OUT_DIR / "applicants.html").write_text(page, encoding="utf-8")


def write_home(apps: list[dict]) -> None:
    fees = "".join(f"<tr><td>{escape(t)}</td><td class='n'>CAD ${a}</td></tr>"
                   for t, a in GOVERNMENT_ITEMS)

    page = f"""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{AGENCY} - Caregiver placement to Edmonton, Canada</title>
<style>{BASE_CSS}</style>
<header class="site"><div class="wrap">
<a class="brand" href="index.html">{AGENCY.upper()}<small>{LICENSE} · Manila</small></a>
<nav><a href="#offer">The offer</a><a href="applicants.html">Roster</a>
<a href="#process">Process</a><a href="#fees">Fees</a></nav>
</div></header>
<div class="wrap">
<div class="hero">
<p class="kicker">Licensed by the DMW · Licence {LICENSE}</p>
<h1>Caregiver work in Edmonton, with the paperwork done properly.</h1>
<p class="lead">We place caregivers with {EMPLOYER}, a licensed care home in
Edmonton, Alberta. One employer, one route, a fixed fee schedule, and a document
trail you can download at every stage. The placement fee is the employer's -
you never pay it.</p>
<div class="cta"><a class="btn p" href="#offer">See the open offer</a>
<a class="btn s" href="applicants.html">Roster</a></div>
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
<ul><li>CAD $25.00 per hour, 40 hours per week</li>
<li>24-month contract, renewable</li>
<li>Accommodation provided by the employer</li>
<li>Start date within five days of arrival</li>
<li>Airfare prepaid by the employer, Manila to Edmonton</li></ul>
<div class="cta"><a class="btn p" href="applicants.html">See the roster</a></div>
</div>
</section>
<section id="applicants">
<p class="kicker">Roster · password</p>
<h2>Applicants</h2>
<p>The roster sits behind its own password, separate from the office password
that opens a file. Nothing indexes it.</p>
<div class="cta"><a class="btn p" href="applicants.html">Open the roster</a></div>
</section>
<section id="process">
<p class="kicker">How it runs</p>
<h2>Four stages, each with a document</h2>
<p>Nothing is verbal. Every step produces a PDF on your own page, and a stage
only appears once it is reached - so the file never shows more than it should.
The LMIA approval letter and its annexes stay behind the office password.</p>
<ol class="steps">
<li><strong>Offer.</strong> The job offer letter is issued with the wage,
contract, LMIA number and the full fee schedule. Stage 1 processing is due on
acceptance.</li>
<li><strong>Receipt.</strong> Stage 1 is receipted in full. The outstanding
stage 2 figure is stated plainly on the same page.</li>
<li><strong>Pre-approval.</strong> Eligibility is confirmed and settlement funds
are recorded as received and held.</li>
<li><strong>Approval, itinerary and arrival sheet.</strong> The permit is
approved, the flight is booked and frozen, and the pickup instructions are issued
with the port of entry letter.</li>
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
{fees}
<tr><td>Agency handling</td><td class="n">CAD ${HANDLING_CAD}</td></tr>
<tr><td>Stage 2 converted at {RATE:.2f}</td>
<td class="n">PHP {SETTLEMENT_LOCAL:,}</td></tr>
<tr class="total"><td>Total payable by you</td>
<td class="n">PHP {FEE_LOCAL:,}</td></tr>
</table>
<p class="note">Of stage 2, the government portion (PHP {GOVERNMENT_LOCAL:,}) is
IRCC's own charge and is held and returned to you on arrival. Only the
CAD ${HANDLING_CAD} handling line is retained. The peso figures are fixed at
{RATE:.2f} on {RATE_DATE}. Both stages are refunded in full if the permit is
refused.</p>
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
Hiring employer: {EMPLOYER}, Edmonton, Alberta.
</div></footer>"""
    (OUT_DIR / "index.html").write_text(page, encoding="utf-8")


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


def write_keys(apps: list[dict]) -> None:
    """Plain-text mirror of the passwords, for the office only."""
    body = "\n".join(f"{v['name']}\t{folder(v)}\t{v['password']}" for v in apps)
    KEYS.write_text(body + "\n", encoding="utf-8")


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
        create_lmia(v, issued)
        create_lmia_annex(v, issued)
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
    ap.add_argument("--cancel", metavar="NAME",
                    help="drop this applicant off the roster, keep the page")
    ap.add_argument("--restore", metavar="NAME",
                    help="put a cancelled applicant back on the roster")
    ap.add_argument("--show", action="store_true",
                    help="print the page passwords and exit")
    args = ap.parse_args()

    ensure_assets()
    OUT_DIR.mkdir(exist_ok=True)
    apps, dirty = load_apps()

    if args.show:
        if dirty:
            save_apps(apps)
        write_keys(apps)
        for v in apps:
            print(f"{v['name']:<28} {folder(v):<30} {v['password']}")
        print(f"\noffice password: {OFFICE_PASSWORD}")
        print(f"roster password: {ROSTER_PASSWORD}")
        return

    if date.today() > LICENSE_VALID_UNTIL:
        print(f"WARNING: licence {LICENSE} shows validity to "
              f"{LICENSE_VALID_UNTIL:%d %B %Y}, now passed.")

    for flag, state in (("cancel", True), ("restore", False)):
        name = getattr(args, flag)
        if not name:
            continue
        hits = [v for v in apps if v["name"].casefold() == name.strip().casefold()]
        if not hits:
            raise SystemExit(f"no applicant named {name!r}")
        for v in hits:
            v["archived"] = state
        dirty = True
        print(f"{'cancelled' if state else 'restored'}: {hits[0]['name']}")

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
    write_keys(apps)

    # Public surface: rebuilt every run, same window as the roster PDF.
    write_home(apps)
    write_applicants(apps)
    create_roster(apps)
    print(f"roster: {len(roster(apps))} of {ROSTER_MAX} listed")
    print(f"office password: {OFFICE_PASSWORD}")
    print(f"roster password: {ROSTER_PASSWORD}")
    print(f"passwords: {KEYS}")
    print("done")


if __name__ == "__main__":
    main()
