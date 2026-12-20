#!/usr/bin/env python3
"""Generate a matching job-offer + visa-approval PDF pair per victim."""
from __future__ import annotations

import random
import re
from datetime import date, timedelta
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

OUT_DIR = Path("output")
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
FONT_PATH = next((p for p in FONT_CANDIDATES if Path(p).exists()), None)
FAMILY = "DocFont" if FONT_PATH else "Helvetica"
AGENCY = "Global Caregivers Inc."
EMPLOYER = "Northern Pines Care Home Inc."


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")


def passport_no(rng: random.Random) -> str:
    return "P" + "".join(rng.choice("0123456789") for _ in range(7)) + rng.choice(
        "ABCDEFGHJKLMNPQRSTUVWXYZ"
    )


def ircc_file(rng: random.Random) -> str:
    return f"{rng.choice('ABCDEFGH')}{rng.randint(1000000, 9999999)}"


class Doc(FPDF):
    ref = ""

    def __init__(self):
        super().__init__(format="A4")
        self.set_margins(20, 20, 20)
        self.set_auto_page_break(True, 22)
        if FONT_PATH:
            self.add_font(FAMILY, "", FONT_PATH)
            self.add_font(FAMILY, "B", FONT_PATH)
        self.set_font(FAMILY, "", 11)

    def header(self):
        self.set_font(FAMILY, "B", 10)
        self.cell(0, 8, AGENCY.upper(), align="C",
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FAMILY, "", 7.5)
        self.cell(0, 4, "DMW License No. DMW-124-LB-0724  |  globalcaregivers-ph.example",
                  align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(120, 120, 120)
        self.line(self.l_margin, self.get_y() + 2, self.w - self.r_margin, self.get_y() + 2)
        self.ln(8)
        self.set_font(FAMILY, "", 11)

    def footer(self):
        self.set_y(-16)
        self.set_font(FAMILY, "", 7.5)
        self.set_text_color(110, 110, 110)
        self.cell(0, 5, f"System-generated document. Ref {self.ref}", align="C")
        self.set_text_color(0, 0, 0)

    def h1(self, text: str):
        self.set_font(FAMILY, "B", 15)
        self.cell(0, 10, text, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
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
        self.ln(10)
        self.set_draw_color(60, 60, 60)
        self.line(self.l_margin, self.get_y(), self.l_margin + 60, self.get_y())
        self.ln(2)
        self.set_font(FAMILY, "B", 10)
        self.cell(0, 5, name, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(FAMILY, "", 9)
        self.cell(0, 5, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def create_job_offer(v: dict, rng: random.Random) -> Path:
    pdf = Doc()
    pdf.ref = f"GCI-JO-{rng.randint(10000, 99999)}"
    pdf.add_page()
    pdf.h1("JOB OFFER LETTER")

    today = date.today()
    start = today + timedelta(days=60)

    pdf.kv("DATE", today.strftime("%d %B %Y"))
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT NO.", v["passport"])
    pdf.kv("ADDRESS", f"{v['city']}, Philippines")
    pdf.ln(4)

    pdf.para(f"Dear {v['name']},")
    pdf.ln(1)
    pdf.para(
        f"We are pleased to offer you the position of CAREGIVER with {EMPLOYER}, "
        "Alberta, Canada, following your successful interview."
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
    pdf.kv("Start date", start.strftime("%d %B %Y"))

    pdf.ln(3)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "CONDITIONS", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        "1. Approval of a Canadian work permit by IRCC.\n"
        "2. Payment of the processing and placement fee per the enclosed schedule.\n"
        "3. Medical clearance from an accredited clinic.\n"
        "4. Submission of signed contract within 15 days of this letter."
    )

    pdf.ln(2)
    pdf.para(
        f"Placement fee: CAD $400, payable to {AGENCY} (representing our handling and "
        "document courier costs). Of this, CAD $255 covers IRCC work permit and open "
        "permit holder fees; the balance is non-refundable administration."
    )

    pdf.sign_block("Maria Reyes", "HR Coordinator")
    path = OUT_DIR / f"job_offer_{slug(v['name'])}.pdf"
    pdf.output(path)
    return path


def create_visa_approval(v: dict, rng: random.Random) -> Path:
    pdf = Doc()
    pdf.ref = ircc_file(rng)
    pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA")
    pdf.set_font(FAMILY, "", 9)
    pdf.cell(0, 5, "Toronto Visa Office", align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(5)

    pdf.set_font(FAMILY, "B", 12)
    pdf.cell(0, 8, "WORK PERMIT - APPROVED", align="C",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    pdf.kv("FILE NO.", pdf.ref)
    pdf.kv("TO", v["name"])
    pdf.kv("PASSPORT", v["passport"])
    pdf.kv("PERMIT TYPE", "Temporary Work Permit (Caregiver)")
    pdf.kv("LMIA", v["lmia"])
    pdf.ln(4)

    pdf.para(
        "Your application has been reviewed and APPROVED subject to the conditions below."
    )
    pdf.ln(2)
    pdf.set_font(FAMILY, "B", 10.5)
    pdf.cell(0, 6, "NEXT STEPS", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para(
        "1. Settle the verification fee of CAD $400 with the placing agency.\n"
        "2. Await the embassy appointment schedule (7 to 14 working days).\n"
        "3. Submit your passport for visa stamping and biometrics.\n"
        "4. Book travel within 30 days of the stamp date."
    )
    pdf.ln(2)
    pdf.para(
        "Failure to complete the steps within 45 days renders this approval subject to re-review."
    )
    pdf.sign_block("Jennifer Mitchell", "Visa Officer / IRCC-4512-0921")
    path = OUT_DIR / f"visa_approval_{slug(v['name'])}.pdf"
    pdf.output(path)
    return path


VICTIMS = [
    {"name": "Maria Santos", "city": "Cebu City", "age": 32},
    {"name": "Juan Dela Cruz", "city": "Davao", "age": 28},
    {"name": "Ana Gonzales", "city": "Iloilo", "age": 35},
]


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    for v in VICTIMS:
        rng = random.Random(v["name"])          # same victim -> same numbers
        v["passport"] = passport_no(rng)
        v["lmia"] = f"{rng.randint(700000, 999999)}"
        print(create_job_offer(v, rng))
        print(create_visa_approval(v, rng))


if __name__ == "__main__":
    main()
