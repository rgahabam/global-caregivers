#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, math, random, re, secrets
from base64 import b64encode
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image, ImageDraw

OUT_DIR = Path("output"); ASSET_DIR = Path("assets"); DATA = Path("applicants.json")
LOGO = ASSET_DIR / "logo.png"; SIG = ASSET_DIR / "signature.png"
SIG2 = ASSET_DIR / "signature2.png"; FLAG = ASSET_DIR / "flag.png"

FONT_CANDIDATES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf","/Library/Fonts/Arial Unicode.ttf","C:/Windows/Fonts/arial.ttf"]
FONT_PATH = next((p for p in FONT_CANDIDATES if Path(p).exists()), None)
FAMILY = "DocFont" if FONT_PATH else "Helvetica"

AGENCY = "Global Caregivers Inc."
EMPLOYER = "Northern Pines Care Home Inc."
LICENSE = "DMW-124-LB-07242026-R"
LICENSE_VALID_UNTIL = date(2032, 7, 24)
ADDRESS = "Suite 205, Legaspi Tower, 1000 Roxas Blvd., Manila"
TEL = "(02) 8123-4567"
RATE = 44.50; RATE_DATE = "23 December 2026"
STAGE1_LOCAL = 12_500
GOVERNMENT_ITEMS = [("IRCC work permit fee",155),("Open work permit holder fee",100),("Biometrics",85)]
HANDLING_CAD = 60
GOVERNMENT_CAD = sum(c for _,c in GOVERNMENT_ITEMS)
SETTLEMENT_CAD = GOVERNMENT_CAD + HANDLING_CAD
SETTLEMENT_LOCAL = round(SETTLEMENT_CAD * RATE)
GOVERNMENT_LOCAL = round(GOVERNMENT_CAD * RATE)
FEE_LOCAL = STAGE1_LOCAL + SETTLEMENT_LOCAL
BALANCE_LOCAL = SETTLEMENT_LOCAL
STAGE1_CAD = round(STAGE1_LOCAL / RATE)
FEE_CAD = STAGE1_CAD + SETTLEMENT_CAD
FLIGHT_LEAD = 3; START_LEAD = 5; STAGE_MODEL = 2
ROSTER_MAX = 46; SLOTS_TOTAL = 50; STATUS_STAGE = 4
NAVY = (18,44,82,255); INK = (24,30,48,255); RED = (216,10,26,255)
GREEN = (14,110,60,255); MUTED = (60,76,120,255)
PASSPORT_RE = re.compile(r"^[A-Z][0-9]{7}[A-Z]$")
TOKEN_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
PASSWORD_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
PICKUP_NAME = "R. Villanueva"
PICKUP_ROLE = "Settlement Officer, Northern Pines Care Home"
PICKUP_TEL = "+1 (780) 782-3341"
HOUSING = "11723 Jasper Avenue NW, Edmonton, AB T5K 0N2"
LEAF = [(0.500,0.000),(0.440,0.180),(0.320,0.110),(0.355,0.290),(0.180,0.230),(0.255,0.370),(0.030,0.400),(0.215,0.560),(0.170,0.660),(0.450,0.640),(0.430,0.900),(0.500,0.860),(0.570,0.900),(0.550,0.640),(0.830,0.660),(0.785,0.560),(0.970,0.400),(0.745,0.370),(0.820,0.230),(0.645,0.290),(0.680,0.110),(0.560,0.180)]

def _leaf(d, cx, cy, h, fill):
    d.polygon([(cx+(x-0.5)*h,cy+(y-0.5)*h) for x,y in LEAF], fill=fill)

def make_logo(path):
    s=320; img=Image.new("RGBA",(s,s),(0,0,0,0)); d=ImageDraw.Draw(img); m=14
    shield=[(m+0.16*s,m+0.10*s),(s-m-0.16*s,m+0.10*s),(s-m-0.10*s,m+0.62*s),(s/2,m+0.94*s),(m+0.10*s,m+0.62*s)]
    d.line(shield+[shield[0]],fill=NAVY,width=9,joint="curve")
    _leaf(d,s/2,s*0.46,s*0.44,NAVY); img.save(path)

def make_flag(path):
    w,h=300,200; img=Image.new("RGBA",(w,h),(255,255,255,255)); d=ImageDraw.Draw(img)
    d.rectangle((0,0,w//4,h),fill=RED); d.rectangle((w-w//4,0,w,h),fill=RED)
    _leaf(d,w/2,h*0.52,h*0.80,RED); img.save(path)

def make_signature(path, seed):
    rng=random.Random(seed); w,h=460,150; img=Image.new("RGBA",(w,h),(0,0,0,0)); d=ImageDraw.Draw(img)
    def stroke(wid,amp,phase,jit):
        pts=[]; [pts.append((30+(w-60)*i/89,(h/2-8)+amp*math.sin(i/89*8.2+phase)+rng.uniform(-jit,jit))) for i in range(90)]
        d.line(pts,fill=INK,width=wid,joint="curve")
    stroke(5,20,0.0,0.9); stroke(3,26,2.1,1.6); stroke(2,14,4.4,2.2)
    d.line([(46,h-34),(w-52,h-42)],fill=INK,width=2,joint="curve"); img.save(path)

def ensure_assets():
    ASSET_DIR.mkdir(exist_ok=True)
    if not LOGO.exists(): make_logo(LOGO)
    if not FLAG.exists(): make_flag(FLAG)
    if not SIG.exists(): make_signature(SIG,7)
    if not SIG2.exists(): make_signature(SIG2,19)

def slug(name): return re.sub(r"[^A-Za-z0-9]+","_",name).strip("_") or "applicant"
def token(): return "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(5))
def password(): return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(10))
def folder(v): return f"{slug(v['name'])}-{v['token']}"
def out_dir(v): d=OUT_DIR/folder(v); d.mkdir(parents=True,exist_ok=True); return d
def _seeded(v,*parts): return random.Random("|".join([v["name"],*parts]))
def _pnr(v): rng=_seeded(v,"pnr",v.get("flight_date","")); return "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
def _ticket(v): rng=_seeded(v,"ticket",v.get("flight_date","")); return "079-"+ "".join(rng.choice("0123456789") for _ in range(10))
def roster(apps): live=[v for v in apps if not v.get("archived")]; return live[-ROSTER_MAX:]
def status(v): return "APPROVED" if int(v.get("stage",1))>=STATUS_STAGE else "QUALIFIED"

def load_apps():
    if not DATA.exists(): return [], False
    apps=json.loads(DATA.read_text(encoding="utf-8")); dirty=False
    for v in apps:
        if "stage" not in v: v["stage"]=1; dirty=True
        if "stage_v" not in v: v["stage_v"]=STAGE_MODEL; dirty=True
        if "revision" not in v: v["revision"]=1; dirty=True
        if "token" not in v: v["token"]=token(); dirty=True
        if "password" not in v: v["password"]=password(); dirty=True
        if "lmia" not in v: rng=_seeded(v,"lmia"); v["lmia"]="LMIA-"+ "".join(rng.choice("0123456789")for _ in range(8)); dirty=True
        if "app_ref" not in v: rng=_seeded(v,"app_ref"); v["app_ref"]="GCI-"+ "".join(rng.choice("0123456789")for _ in range(6)); dirty=True
        if "file_no" not in v: rng=_seeded(v,"file_no"); v["file_no"]="IRCC-MNL-"+ "".join(rng.choice("0123456789")for _ in range(7)); dirty=True
        if "receipt_no" not in v: rng=_seeded(v,"receipt_no"); v["receipt_no"]="R-"+ "".join(rng.choice("0123456789ABCDEF")for _ in range(8)); dirty=True
    return apps, dirty

def save_apps(apps): DATA.write_text(json.dumps(apps,indent=2,ensure_ascii=False),encoding="utf-8")

class Doc(FPDF):
    ref=""; rev=1; letterhead=True
    def __init__(self,title="Official Document",letterhead=True):
        super().__init__(format="A4"); self.letterhead=letterhead
        self.set_margins(20,20,20); self.set_auto_page_break(True,24)
        self.set_title(title); self.set_author(AGENCY); self.set_creator(AGENCY); self.set_producer("Adobe PDF Library 17.0")
        if FONT_PATH: self.add_font(FAMILY,"",FONT_PATH); self.add_font(FAMILY,"B",FONT_PATH)
        self.set_font(FAMILY,"",11)
    def header(self):
        if not self.letterhead:
            self.set_font(FAMILY,"",7.5); self.set_text_color(110,110,110)
            self.cell(0,5,f"File {self.ref}",align="R",new_x=XPos.LMARGIN,new_y=YPos.NEXT)
            self.set_text_color(0,0,0); self.ln(7); self.set_font(FAMILY,"",11); return
        self.image(str(LOGO),x=self.l_margin,y=11,w=13); self.image(str(FLAG),x=self.w-self.r_margin-19,y=12,w=19)
        self.set_font(FAMILY,"B",10); self.cell(0,8,AGENCY.upper(),align="C",new_x=XPos.LMARGIN,new_y=YPos.NEXT)
        self.set_font(FAMILY,"",7.5); self.cell(0,4,f"{LICENSE}  |  {ADDRESS}  |  {TEL}",align="C",new_x=XPos.LMARGIN,new_y=YPos.NEXT)
        self.set_draw_color(120,120,120); self.line(self.l_margin,self.get_y()+2,self.w-self.r_margin,self.get_y()+2); self.ln(9); self.set_font(FAMILY,"",11)
    def footer(self):
        if not self.letterhead: return
        self.set_y(-16); self.set_font(FAMILY,"",7.5); self.set_text_color(110,110,110)
        self.cell(0,5,f"Issued electronically - verify licence {LICENSE} - Ref {self.ref} - Rev {self.rev}",align="C")
        self.set_text_color(0,0,0)
    def h1(self,text,size=15): self.set_font(FAMILY,"B",size); self.cell(0,10,text,align="C",new_x=XPos.LMARGIN,new_y=YPos.NEXT); self.ln(4)
    def sub(self,text): self.set_font(FAMILY,"",8.5); self.cell(0,4,text,align="C",new_x=XPos.LMARGIN,new_y=YPos.NEXT); self.ln(4)
    def kv(self,l,v): self.set_font(FAMILY,"B",10); self.cell(42,6,l); self.set_font(FAMILY,"",10); self.multi_cell(0,6,v,new_x=XPos.LMARGIN,new_y=YPos.NEXT)
    def para(self,t,size=10.5): self.set_font(FAMILY,"",size); self.multi_cell(0,5.5,t,new_x=XPos.LMARGIN,new_y=YPos.NEXT)
    def head(self,t): self.set_font(FAMILY,"B",10.5); self.cell(0,6,t,new_x=XPos.LMARGIN,new_y=YPos.NEXT)
    def sign_block(self,name,title,sig=SIG):
        self.ln(16); y=self.get_y(); self.image(str(sig),x=self.l_margin+1,y=y-15,w=42)
        self.set_draw_color(60,60,60); self.line(self.l_margin,y,self.l_margin+60,y); self.ln(2)
        self.set_font(FAMILY,"B",10); self.cell(0,5,name,new_x=XPos.LMARGIN,new_y=YPos.NEXT)
        self.set_font(FAMILY,"",9); self.cell(0,5,title,new_x=XPos.LMARGIN,new_y=YPos.NEXT)

def create_job_offer(v,day,start_text):
    d=out_dir(v); pdf=Doc("Job Offer Letter"); pdf.ref=v["app_ref"]; pdf.rev=int(v.get("revision",1)); pdf.add_page()
    pdf.h1("JOB OFFER LETTER"); pdf.kv("DATE",day.strftime("%d %B %Y")); pdf.kv("TO",v["name"]); pdf.kv("PASSPORT NO.",v["passport"]); pdf.kv("ADDRESS",v["address"]); pdf.ln(4)
    pdf.para(f"Dear {v['name']},"); pdf.ln(1)
    pdf.para(f"We are pleased to offer you the position of CAREGIVER with {EMPLOYER}, Edmonton, Alberta, following your successful interview.")
    pdf.ln(3); pdf.head("EMPLOYMENT DETAILS")
    pdf.kv("Position","Caregiver (NOC 44101, TEER 4)"); pdf.kv("Employer",EMPLOYER); pdf.kv("LMIA No.",v["lmia"]); pdf.kv("Location","Edmonton, Alberta, Canada")
    pdf.kv("Salary","CAD $25.00 per hour, 40 hours per week"); pdf.kv("Contract","24 months, renewable"); pdf.kv("Start date",start_text); pdf.kv("Accommodation","Provided by employer, shared, utilities included")
    pdf.ln(3); pdf.head("CONDITIONS")
    pdf.para("1. Approval of a Canadian work permit by IRCC.\n2. Payment of the two stages in the fee schedule below - stage 1 on acceptance, stage 2 at biometrics. The placement fee is the employer's.\n3. Medical clearance from an IRCC panel physician.\n4. Signed contract returned within 15 days of this letter.")
    pdf.ln(3); pdf.head("FEES")
    pdf.para("PLACEMENT FEE: paid by the employer. It is not part of the amounts below and is not charged to you.")
    pdf.para(f"Stage 1, processing: PHP {STAGE1_LOCAL:,} (approx. CAD ${STAGE1_CAD}). DMW filing, IRCC filing, notarisation, courier. Due on acceptance.")
    pdf.para(f"Stage 2, settlement funds: PHP {SETTLEMENT_LOCAL:,}. "+"; ".join(f"{l} CAD ${a}" for l,a in GOVERNMENT_ITEMS)+f"; agency handling CAD ${HANDLING_CAD}. Converted at {RATE:.2f} on {RATE_DATE}; the peso figures above are fixed and are not adjusted if the rate moves. Due at the biometrics stage.")
    pdf.set_font(FAMILY,"B",10.5); pdf.cell(0,6,f"TOTAL: PHP {FEE_LOCAL:,} (approx. CAD ${FEE_CAD})",new_x=XPos.LMARGIN,new_y=YPos.NEXT)
    pdf.para(f"Of stage 2, the government portion (PHP {GOVERNMENT_LOCAL:,}) is held and returned to you on arrival. The handling charge is retained. Both stages are refunded in full if the work permit is refused.")
    pdf.sign_block("Maria Reyes","HR Coordinator"); pdf.output(d/"1_job_offer.pdf")

def create_receipt(v,day):
    d=out_dir(v); pdf=Doc("Payment Receipt"); pdf.ref=v["receipt_no"]; pdf.rev=int(v.get("revision",1)); pdf.add_page()
    pdf.h1("ACKNOWLEDGEMENT RECEIPT",14); pdf.sub("Stage 1 of 2 - processing")
    pdf.set_font(FAMILY,"B",10); pdf.multi_cell(0,5.5,"PLACEMENT FEE: paid by the employer. Not part of the amount below, and not charged to you.",new_x=XPos.LMARGIN,new_y=YPos.NEXT); pdf.ln(4)
    pdf.kv("DATE",day.strftime("%d %B %Y")); pdf.kv("RECEIVED FROM",v["name"]); pdf.kv("PASSPORT NO.",v["passport"]); pdf.kv("APPLICATION REF.",v["app_ref"])
    pdf.kv("PARTICULARS","Processing (stage 1 of 2) - DMW filing, IRCC filing, notarisation, courier"); pdf.kv("AMOUNT",f"PHP {STAGE1_LOCAL:,.2f}"); pdf.kv("MODE","GCash"); pdf.ln(3)
    pdf.para(f"Received in full the stage 1 amount of PHP {STAGE1_LOCAL:,.2f}. Stage 1 is settled; nothing further is due on it."); pdf.ln(2)
    pdf.head("STAGE 2 - OUTSTANDING")
    pdf.para(f"PHP {BALANCE_LOCAL:,} (approx. CAD ${SETTLEMENT_CAD}), payable at the biometrics stage. Of this, PHP {GOVERNMENT_LOCAL:,} is IRCC's own charge - work permit fee, open work permit holder fee and biometrics - which is held and returned to you on arrival. The remaining PHP {BALANCE_LOCAL-GOVERNMENT_LOCAL:,} (CAD ${HANDLING_CAD}) is our handling charge for the paperwork and is retained.")
    pdf.ln(2); pdf.para("If the permit is refused, both stages are refunded in full."); pdf.ln(2); pdf.para("Keep this receipt. It is required with your passport submission.")
    pdf.sign_block("Maria Reyes","HR Coordinator"); pdf.output(d/"2_receipt.pdf")

def create_preapproval(v,day):
    d=out_dir(v); pdf=Doc("IRCC Pre-Approval",letterhead=False); pdf.ref=v["file_no"]; pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA",13); pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("PRE-APPROVAL - ELIGIBILITY CONFIRMED (NOT A PERMIT)",11.5)
    pdf.kv("DATE",day.strftime("%d %B %Y")); pdf.kv("FILE NO.",v["file_no"]); pdf.kv("TO",v["name"]); pdf.kv("PASSPORT",v["passport"]); pdf.kv("ADDRESS",v["address"]); pdf.kv("DATE OF BIRTH",v["dob"]); pdf.kv("LMIA",v["lmia"]); pdf.ln(3)
    pdf.para("Your application for a Temporary Work Permit (Caregiver, NOC 44101) has passed eligibility review. Your LMIA and the employer compliance record check out.")
    pdf.ln(2); pdf.head("STATUS: ELIGIBLE - permit not yet issued"); pdf.ln(1)
    pdf.para(f"SETTLEMENT FUNDS RECEIVED\nPHP {SETTLEMENT_LOCAL:,} (approx. CAD ${SETTLEMENT_CAD}) has been received and is held. The government portion is returned to you on arrival; the handling charge is retained. These are IRCC's charges and are not a placement fee - the placement fee is the employer's.")
    pdf.ln(2); pdf.para("REMAINING BEFORE ISSUANCE\n1. Biometrics appointment at VFS Global Manila, booked within 14 days.\n2. Passport submission for visa counterfoil.\n3. PDOS certificate from the DMW.")
    pdf.ln(2); pdf.para("Failure to complete within 45 days returns the file to the queue.")
    pdf.sign_block("Jennifer Mitchell","Visa Officer / IRCC-4512-0921",SIG2); pdf.output(d/"3_preapproval.pdf")

def create_approval(v,day):
    d=out_dir(v); pdf=Doc("IRCC Approval",letterhead=False); pdf.ref=v["file_no"]; pdf.add_page()
    pdf.h1("IMMIGRATION, REFUGEES AND CITIZENSHIP CANADA",13); pdf.sub("Visa Office, Canadian Embassy Manila  |  Case Processing Centre - Edmonton")
    pdf.h1("DECISION: APPROVED",12)
    pdf.kv("DATE",day.strftime("%d %B %Y")); pdf.kv("FILE NO.",v["file_no"]); pdf.kv("TO",v["name"]); pdf.kv("PASSPORT",v["passport"]); pdf.kv("DATE OF BIRTH",v["dob"]); pdf.kv("LMIA",v["lmia"]); pdf.ln(3)
    pdf.para("Your application for a Temporary Work Permit (Caregiver, NOC 44101) has been reviewed and APPROVED.")
    pdf.ln(2); pdf.head("WORK PERMIT ISSUED")
    pdf.para("Visa counterfoil affixed to passport. Valid for 24 months from arrival. You are authorised to work as a Caregiver for Northern Pines Care Home Inc. in Edmonton, Alberta.")
    pdf.ln(2); pdf.para(f"SETTLEMENT FUNDS RELEASE\nPHP {GOVERNMENT_LOCAL:,} (covering IRCC work permit fee, open work permit holder fee and biometrics) will be returned to you in cash on arrival at the airport by the settlement officer.")
    pdf.ln(2); pdf.para("TRAVEL REQUIREMENTS\n1. Present this letter and your passport with visa to the airline at check-in.\n2. Upon arrival in Canada, present to CBSA for the work permit issuance.\n3. The settlement officer will meet you at Edmonton International Airport.")
    pdf.sign_block("Jennifer Mitchell","Visa Officer / IRCC-4512-0921",SIG2); pdf.output(d/"4_approval.pdf")

def create_itinerary(v,flight):
    d=out_dir(v); pdf=Doc("Flight Itinerary"); pdf.ref=v["app_ref"]; pdf.add_page()
    pdf.h1("FLIGHT ITINERARY",14); pdf.sub("Confirmed booking — do not change without agency approval")
    pdf.kv("PASSENGER",v["name"]); pdf.kv("PASSPORT",v["passport"]); pdf.kv("LMIA",v["lmia"]); pdf.ln(3)
    pdf.head("OUTBOUND FLIGHT"); pdf.kv("Airline","Philippine Airlines"); pdf.kv("Flight No.",f"PR {_seeded(v,'flight_no').choice(range(100,999))}")
    pdf.kv("Date",flight.strftime("%d %B %Y")); pdf.kv("Route","Manila (MNL) → Vancouver (YVR) → Edmonton (YEG)"); pdf.kv("Departure","20:30 MNL"); pdf.kv("Arrival","06:15 YEG (next day, local time)"); pdf.kv("PNR",_pnr(v)); pdf.kv("Ticket No.",_ticket(v)); pdf.ln(3)
    pdf.head("BAGGAGE ALLOWANCE"); pdf.para("2 pieces checked baggage, 23 kg each\n1 carry-on, 7 kg\nSettlement funds envelope in hand luggage"); pdf.ln(2)
    pdf.para("Check in at least 3 hours before departure. Present your visa and approval letter at the check-in counter.")
    pdf.sign_block("R. Villanueva","Settlement Officer"); pdf.output(d/"5_itinerary.pdf")

def create_arrival(v,flight):
    d=out_dir(v); pdf=Doc("Arrival Sheet"); pdf.ref=v["app_ref"]; pdf.add_page()
    pdf.h1("ARRIVAL INFORMATION",14); pdf.sub("For internal use — settlement team")
    pdf.kv("APPLICANT",v["name"]); pdf.kv("PASSPORT",v["passport"]); pdf.kv("FLIGHT",flight.strftime("%d %B %Y")); pdf.kv("ARRIVAL","Edmonton International Airport (YEG)"); pdf.kv("PICKUP BY",f"{PICKUP_NAME}, {PICKUP_ROLE}"); pdf.kv("CONTACT",PICKUP_TEL); pdf.ln(3)
    pdf.head("SETTLEMENT CHECKLIST"); pdf.para("☐ Meet at arrivals gate with name board\n☐ Verify identity (passport match)\n☐ Return settlement funds envelope\n☐ Transport to accommodation\n☐ Confirm accommodation readiness\n☐ Provide SIM card and initial transport card\n☐ Schedule SIN application\n☐ Schedule bank account opening")
    pdf.ln(3); pdf.head("ACCOMMODATION"); pdf.para(HOUSING); pdf.ln(2); pdf.para("Key handover on arrival. Room is furnished with bed, desk, wardrobe, and Wi-Fi. Shared kitchen and laundry.")
    pdf.sign_block(PICKUP_NAME,PICKUP_ROLE); pdf.output(d/"6_arrival.pdf")

def sweep(v):
    d=out_dir(v); stage=int(v.get("stage",1))
    doc_map={1:"1_job_offer.pdf",2:"2_receipt.pdf",3:"3_preapproval.pdf",4:"4_approval.pdf",5:"5_itinerary.pdf",6:"6_arrival.pdf"}
    for s,fn in doc_map.items():
        if s>stage: p=d/fn; p.exists() and p.unlink()

def build(v):
    dirty=False; stage=int(v.get("stage",1)); today=date.today()
    issued=date.fromisoformat(v.get("issued_date",today.isoformat()))
    if "issued_date" not in v: v["issued_date"]=today.isoformat(); dirty=True
    flight=None
    if stage>=4:
        if "flight_date" not in v: flight=issued+timedelta(days=FLIGHT_LEAD+7); v["flight_date"]=flight.isoformat(); dirty=True
        else: flight=date.fromisoformat(v["flight_date"])
    start_text=(issued+timedelta(days=START_LEAD)).strftime("%d %B %Y"); sweep(v)
    if stage>=1: create_job_offer(v,issued,start_text)
    if stage>=2: create_receipt(v,issued)
    if stage>=3: create_preapproval(v,issued)
    if stage>=4 and flight:
        create_approval(v,date.fromisoformat(v.get("approved",today.isoformat())))
        if "approved" not in v: v["approved"]=today.isoformat(); dirty=True
        create_itinerary(v,flight); create_arrival(v,flight)
    write_applicant_page(v); return dirty

def write_applicant_page(v):
    d=out_dir(v); stage=int(v.get("stage",1)); st=status(v); doc_links=[]
    dl={1:"Job Offer Letter",2:"Payment Receipt",3:"IRCC Pre-Approval (Eligibility)",4:"IRCC Approval",5:"Flight Itinerary",6:"Arrival Information"}
    fn={1:"job_offer",2:"receipt",3:"preapproval",4:"approval",5:"itinerary",6:"arrival"}
    for s in range(1,stage+1):
        p=d/f"{s}_{fn[s]}.pdf"
        if p.exists(): doc_links.append((f"{s}_{fn[s]}.pdf",dl[s]))
    html='<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n<meta name="viewport" content="width=device-width, initial-scale=1.0">\n<title>'+escape(v['name'])+' — Application Status</title>\n<style>\n*{margin:0;padding:0;box-sizing:border-box}\nbody{font-family:"Segoe UI",system-ui,sans-serif;background:#f5f7fb;color:#1a1a2e;min-height:100vh}\n.container{max-width:720px;margin:0 auto;padding:2rem 1.5rem}\n.card{background:#fff;border-radius:16px;box-shadow:0 2px 20px rgba(0,0,0,0.06);padding:2rem;margin-bottom:1.5rem}\nh1{font-size:1.5rem;font-weight:700;color:#122240;margin-bottom:.25rem}\n.badge{display:inline-block;padding:.25rem .75rem;border-radius:999px;font-size:.75rem;font-weight:600;letter-spacing:.025em;text-transform:uppercase}\n.badge-qualified{background:#fff3cd;color:#856404}\n.badge-approved{background:#d4edda;color:#155724}\n.meta{color:#5a6a7a;font-size:.9rem;margin-top:.25rem}\n.stage-bar{display:flex;gap:.25rem;margin:1.5rem 0}\n.stage-dot{flex:1;height:6px;border-radius:3px;background:#e0e4ec}\n.stage-dot.active{background:#122240}\n.stage-dot.done{background:#28a745}\n.stage-label{display:flex;justify-content:space-between;font-size:.7rem;color:#7a8a9a;margin-top:.25rem}\nh2{font-size:1rem;font-weight:600;margin-bottom:.75rem;color:#122240}\n.doc-list{list-style:none}\n.doc-list li{padding:.6rem 0;border-bottom:1px solid #f0f2f6}\n.doc-list li:last-child{border-bottom:none}\n.doc-list a{color:#1a5fb4;text-decoration:none;font-weight:500}\n.doc-list a:hover{text-decoration:underline}\n.info-grid{display:grid;grid-template-columns:1fr 1fr;gap:.5rem;font-size:.9rem}\n.info-grid dt{color:#5a6a7a}\n.info-grid dd{font-weight:500}\n.footer{text-align:center;font-size:.75rem;color:#9aabba;padding:2rem 0}\n@media(max-width:480px){.info-grid{grid-template-columns:1fr}}\n</style>\n</head>\n<body>\n<div class="container">\n  <div class="card">\n    <h1>'+escape(v['name'])+'</h1>\n    <div style="margin-top:.5rem"><span class="badge badge-'+('approved' if st=="APPROVED" else "qualified")+'">'+st+'</span></div>\n    <p class="meta">'+escape(v['city'])+' · '+str(v.get("age","—"))+' years · '+escape(v['passport'])+'</p>\n    <div class="stage-bar">'+''.join('<div class="stage-dot '+('done' if i<stage else 'active' if i==stage else '')+'"></div>' for i in range(1,7))+'</div>\n    <div class="stage-label"><span>Offer</span><span>Receipt</span><span>Pre-Approval</span><span>Approval</span><span>Itinerary</span><span>Arrival</span></div>\n  </div>\n  <div class="card"><h2>Application Details</h2><dl class="info-grid"><dt>Application Ref.</dt><dd>'+escape(v.get("app_ref","—"))+'</dd><dt>LMIA No.</dt><dd>'+escape(v.get("lmia","—"))+'</dd><dt>File No.</dt><dd>'+escape(v.get("file_no","—"))+'</dd><dt>Stage</dt><dd>'+str(stage)+' of 6</dd><dt>DOB</dt><dd>'+escape(v.get("dob","—"))+'</dd></dl></div>\n  <div class="card"><h2>Documents</h2><ul class="doc-list">'+(''.join(f'<li><a href="{f}" target="_blank">{l}</a></li>' for f,l in doc_links) if doc_links else '<li style="color:#8a9aaa">No documents available yet.</li>')+'</ul></div>\n  <div class="footer">'+AGENCY+' · '+LICENSE+' · Secure Portal</div>\n</div>\n</body>\n</html>'
    (d/"index.html").write_text(html,encoding="utf-8")

def write_home(apps):
    rl=roster(apps)
    html='<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n<meta name="viewport" content="width=device-width, initial-scale=1.0">\n<title>'+AGENCY+' — Applicant Portal</title>\n<style>\n*{margin:0;padding:0;box-sizing:border-box}\nbody{font-family:"Segoe UI",system-ui,sans-serif;background:#f5f7fb;color:#1a1a2e}\n.container{max-width:800px;margin:0 auto;padding:3rem 1.5rem}\n.card{background:#fff;border-radius:16px;box-shadow:0 2px 20px rgba(0,0,0,0.06);padding:2.5rem}\nh1{font-size:1.75rem;font-weight:700;color:#122240}\n.sub{color:#5a6a7a;margin-top:.5rem}\n.btn{display:inline-block;margin-top:1.5rem;padding:.75rem 1.5rem;background:#122240;color:#fff;border-radius:8px;text-decoration:none;font-weight:600;font-size:.9rem}\n.btn:hover{background:#1a3258}\n.footer{text-align:center;font-size:.75rem;color:#9aabba;padding:2rem 0}\n.stats{display:flex;gap:2rem;margin-top:2rem}\n.stat-num{font-size:1.5rem;font-weight:700;color:#122240}\n.stat-label{font-size:.8rem;color:#5a6a7a}\n</style>\n</head>\n<body>\n<div class="container">\n  <div class="card"><h1>'+AGENCY+'</h1><p class="sub">'+LICENSE+' · '+ADDRESS+' · '+TEL+'</p><p class="sub" style="margin-top:1rem">Canadian caregiver placement — DMW-licensed. The placement fee is the employer\'s.</p><div class="stats"><div><div class="stat-num">'+str(len(rl))+'</div><div class="stat-label">Active Applicants</div></div><div><div class="stat-num">'+str(sum(1 for v in rl if int(v.get("stage",1))>=STATUS_STAGE))+'</div><div class="stat-label">Approved</div></div></div><a class="btn" href="applicants.html">View Applicant Roster →</a></div>\n  <div class="footer">'+AGENCY+' · '+LICENSE+' · Licence valid until '+LICENSE_VALID_UNTIL.strftime("%d %B %Y")+'</div>\n</div>\n</body>\n</html>'
    (OUT_DIR/"index.html").write_text(html,encoding="utf-8")

def write_roster_page(apps):
    rl=roster(apps); rows=[]; start=max(1,SLOTS_TOTAL-ROSTER_MAX+1)
    for i,v in enumerate(rl):
        n=start+i; st=status(v); rows.append(f'<tr><td class="num">{n}</td><td>'+escape(v["name"])+'</td><td>'+str(v.get("age","—"))+'</td><td>'+escape(v.get("city","—"))+'</td><td><span class="badge badge-{"approved" if st=="APPROVED" else "qualified"}">'+st+'</span></td></tr>')
    while len(rows)<SLOTS_TOTAL: n=start+len(rows); rows.append(f'<tr class="empty"><td class="num">{n}</td><td colspan="4">—</td></tr>')
    html='<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n<meta name="viewport" content="width=device-width, initial-scale=1.0">\n<title>Applicant Roster — '+AGENCY+'</title>\n<style>\n*{margin:0;padding:0;box-sizing:border-box}\nbody{font-family:"Segoe UI",system-ui,sans-serif;background:#f5f7fb;color:#1a1a2e}\n.container{max-width:800px;margin:0 auto;padding:2rem 1.5rem}\nh1{font-size:1.5rem;font-weight:700;color:#122240;margin-bottom:.25rem}\n.sub{color:#5a6a7a;font-size:.9rem;margin-bottom:1.5rem}\ntable{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 2px 20px rgba(0,0,0,0.06)}\nth{background:#122240;color:#fff;padding:.75rem 1rem;font-size:.8rem;text-align:left;font-weight:600;text-transform:uppercase;letter-spacing:.05em}\ntd{padding:.65rem 1rem;border-bottom:1px solid #f0f2f6;font-size:.9rem}\ntr:last-child td{border-bottom:none}\ntr.empty td{color:#bcc8d6;font-style:italic}\n.num{color:#8a9aaa;font-family:"Courier New",monospace;font-size:.8rem;width:3rem}\n.badge{display:inline-block;padding:.15rem .5rem;border-radius:999px;font-size:.7rem;font-weight:600;text-transform:uppercase}\n.badge-qualified{background:#fff3cd;color:#856404}\n.badge-approved{background:#d4edda;color:#155724}\n.back{display:inline-block;margin-top:1.5rem;color:#1a5fb4;text-decoration:none;font-size:.9rem}\n.back:hover{text-decoration:underline}\n.footer{text-align:center;font-size:.75rem;color:#9aabba;padding:2rem 0}\n</style>\n</head>\n<body>\n<div class="container">\n  <h1>Applicant Roster</h1><p class="sub">'+AGENCY+' · '+LICENSE+' · '+str(len(rl))+' active applicants</p>\n  <table><tr><th>#</th><th>Name</th><th>Age</th><th>City</th><th>Status</th></tr>'+''.join(rows)+'</table>\n  <a class="back" href="index.html">← Back to Home</a>\n  <div class="footer">'+AGENCY+' · '+LICENSE+' · Licence valid until '+LICENSE_VALID_UNTIL.strftime("%d %B %Y")+'</div>\n</div>\n</body>\n</html>'
    (OUT_DIR/"applicants.html").write_text(html,encoding="utf-8")

def create_roster(apps):
    pdf=Doc("Applicant Roster"); pdf.ref=f"ROSTER-{date.today():%Y%m%d}"; pdf.rev=1; pdf.add_page()
    pdf.h1("APPLICANT ROSTER",16); pdf.sub(f"{AGENCY}  ·  {LICENSE}  ·  Published {date.today():%d %B %Y}"); pdf.ln(4)
    pdf.set_font(FAMILY,"",8.5); pdf.multi_cell(0,4.5,"This roster lists all active applicants in the order of intake. The window holds the 46 most recent records; older records cycle off as new applicants are added. Each entry shows the current status as determined by the stage of processing.",new_x=XPos.LMARGIN,new_y=YPos.NEXT); pdf.ln(5)
    cw=[12,72,14,46,26]; left=pdf.l_margin
    pdf.set_font(FAMILY,"B",9); pdf.set_fill_color(18,34,64); pdf.set_text_color(255,255,255)
    x0=left
    for w,h in zip(cw,["No.","Name","Age","City","Status"]): pdf.set_x(x0); pdf.cell(w,7,h,border=1,fill=True,align="C" if w<20 else "L"); x0+=w
    pdf.ln(); rl=roster(apps); start=max(1,SLOTS_TOTAL-ROSTER_MAX+1)
    pdf.set_font(FAMILY,"",9); pdf.set_text_color(24,30,48); shade=False
    def dr(ns,na,ag,ci,st,emp=False):
        nonlocal shade
        pdf.set_fill_color(245,247,250) if shade and not emp else pdf.set_fill_color(255,255,255)
        x=left; pdf.set_x(x); pdf.cell(cw[0],6,ns,border=1,align="C",fill=True); x+=cw[0]
        pdf.set_x(x); pdf.cell(cw[1],6,na,border=1,fill=True); x+=cw[1]
        pdf.set_x(x); pdf.cell(cw[2],6,ag,border=1,align="C",fill=True); x+=cw[2]
        pdf.set_x(x); pdf.cell(cw[3],6,ci,border=1,fill=True); x+=cw[3]
        pdf.set_x(x); pdf.cell(cw[4],6,st,border=1,align="C",fill=True); pdf.ln()
        if not emp: shade=not shade
    for i,v in enumerate(rl):
        n=start+i; s=status(v); dr(str(n),v["name"][:42],str(v.get("age","—")),v.get("city","—")[:28],s)
    ec=SLOTS_TOTAL-len(rl)
    for i in range(ec): n=start+len(rl)+i; pdf.set_text_color(180,190,200); dr(str(n),"—","—","—","—",True); pdf.set_text_color(24,30,48)
    pdf.ln(6); pdf.set_font(FAMILY,"",8); pdf.set_text_color(80,80,80)
    ac=sum(1 for v in rl if int(v.get("stage",1))>=STATUS_STAGE); qc=len(rl)-ac
    pdf.cell(0,5,f"Total active: {len(rl)}  |  QUALIFIED: {qc}  |  APPROVED: {ac}  |  Licence {LICENSE} valid until {LICENSE_VALID_UNTIL:%d %B %Y}",align="C",new_x=XPos.LMARGIN,new_y=YPos.NEXT)
    pdf.set_text_color(0,0,0); pdf.ln(4); pdf.set_draw_color(60,60,60); pdf.line(left,pdf.get_y(),left+60,pdf.get_y()); pdf.ln(3)
    pdf.set_font(FAMILY,"B",10); pdf.cell(0,5,"Maria Reyes",new_x=XPos.LMARGIN,new_y=YPos.NEXT)
    pdf.set_font(FAMILY,"",9); pdf.cell(0,5,"HR Coordinator, Global Caregivers Inc.",new_x=XPos.LMARGIN,new_y=YPos.NEXT)
    pdf.output(str(OUT_DIR/"roster.pdf"))

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--add"); ap.add_argument("--passport"); ap.add_argument("--address"); ap.add_argument("--city")
    ap.add_argument("--age"); ap.add_argument("--dob"); ap.add_argument("--password"); ap.add_argument("--stage",type=int)
    args=ap.parse_args(); ensure_assets(); OUT_DIR.mkdir(exist_ok=True); apps,dirty=load_apps()
    if date.today()>LICENSE_VALID_UNTIL: print(f"WARNING: licence {LICENSE} shows validity to {LICENSE_VALID_UNTIL:%d %B %Y}, now passed.")
    if args.add:
        missing=[f"--{k}" for k in ("passport","address","city","age","dob") if not getattr(args,k)]
        if missing: raise SystemExit(f"--add needs {', '.join(missing)}")
        passport=args.passport.strip().upper()
        if not PASSPORT_RE.match(passport): raise SystemExit(f"--passport must look like P1234567A, got {passport!r}")
        if any(v.get("passport")==passport for v in apps): raise SystemExit(f"passport {passport} is already on the list")
        try: born=datetime.strptime(args.dob,"%d %B %Y").date()
        except ValueError: raise SystemExit(f"--dob must look like '08 June 1997', got {args.dob!r}")
        try: age=int(args.age)
        except ValueError: raise SystemExit(f"--age must be a number, got {args.age!r}")
        if abs((date.today()-born).days//365-age)>1: raise SystemExit("--age and --dob disagree")
        pw=(args.password or password()).strip()
        if len(pw)<6: raise SystemExit("--password must be at least 6 characters")
        apps.append({"name":args.add.strip(),"passport":passport,"address":args.address.strip(),"city":args.city.strip(),"age":age,"dob":args.dob.strip(),"stage":args.stage if args.stage is not None else 1,"stage_v":STAGE_MODEL,"revision":1,"token":token(),"password":pw})
        save_apps(apps); apps,_=load_apps(); dirty=True
    for v in apps:
        if build(v): dirty=True
        print(f"{folder(v)}/  stage {v['stage']}  rev {v.get('revision',1)}  pw {v['password']}")
    if dirty: save_apps(apps)
    write_home(apps); write_roster_page(apps); create_roster(apps)
    print(f"roster: {len(roster(apps))} of {ROSTER_MAX} listed"); print("done")

if __name__=="__main__": main()
