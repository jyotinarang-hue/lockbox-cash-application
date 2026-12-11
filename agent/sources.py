"""Readers for the test pack: SAP extracts, bank files and remittances.

Everything here only reads files. Nothing in this module can change data.
"""
from __future__ import annotations

import csv
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path

# The project folder (data/, scenarios/, out/, runtime/). Set LOCKBOX_HOME to run against another copy.
ROOT = Path(os.environ.get("LOCKBOX_HOME") or Path(__file__).resolve().parent.parent).resolve()
DATA = ROOT / "data"

MONEY = re.compile(r"\d{1,3}(?:,\d{3})*\.\d{2}")


def money(text: str) -> Decimal:
    return Decimal(text.replace(",", "").replace("$", "").strip())


def cents(text: str) -> Decimal:
    neg = text.strip().startswith("-")
    v = Decimal(int(text.strip().lstrip("-") or 0)) / 100
    return -v if neg else v


def rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return p.name


# ----------------------------------------------------------------- SAP data

def read_csv(name: str) -> list[dict]:
    with open(DATA / "sap" / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@dataclass
class SapData:
    customers: dict
    banks: list
    open_items: list
    cleared_items: list
    aliases: list
    history: list
    senders: list
    deduction_codes: list
    reason_codes: dict
    tolerances: dict
    fx_rates: dict

    @classmethod
    def load(cls) -> "SapData":
        fx = {}
        fx_file = DATA / "sap" / "exchange_rates.csv"
        if fx_file.exists():
            fx = {r["FCURR"]: Decimal(r["UKURS"]) for r in read_csv("exchange_rates.csv")}
        return cls(
            customers={r["KUNNR"]: r for r in read_csv("kna1_customers.csv")},
            banks=read_csv("knbk_customer_banks.csv"),
            open_items=read_csv("bsid_open_items.csv"),
            cleared_items=read_csv("bsad_cleared_items.csv"),
            aliases=[a for a in read_csv("aliases.csv") if a["STATUS"] == "active"],
            history=read_csv("payment_history.csv"),
            senders=read_csv("remittance_senders.csv"),
            deduction_codes=read_csv("customer_deduction_codes.csv"),
            reason_codes={r["SAP_RSTGR"]: r for r in read_csv("reason_codes.csv")},
            tolerances={r["TOL_GROUP"]: r for r in read_csv("tolerance_groups.csv")},
            fx_rates=fx,
        )


# ------------------------------------------------------------------ receipts

@dataclass
class Receipt:
    ref: str                      # bank reference, or lockbox batch/item
    channel: str                  # LOCKBOX, ACH, WIRE, LOCKBOX_GAP
    amount: Decimal
    value_date: date
    payer_text: str = ""
    customer_ref: str = ""
    routing: str = ""
    account: str = ""
    ach_id: str = ""
    trace: str = ""
    refs: list = field(default_factory=list)        # [{xblnr, amount, source}]
    instructed: dict = field(default_factory=dict)  # wire: ccy, amount, rate, charges
    source: str = ""
    lines: list = field(default_factory=list)       # raw evidence lines


def parse_bai2(path: Path) -> tuple[list[Receipt], Decimal]:
    """Returns operating-account credits as receipts, plus the lockbox deposit total."""
    receipts, lockbox_deposit = [], Decimal(0)
    account, as_of = "", date(2000, 1, 1)
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("88,") and records:
            records[-1][1].append(line)
            records[-1][2].append(line[3:].rstrip("\\/ "))
        else:
            records.append([line, [line], []])
    for line, raw, cont in records:
        f = line.rstrip("/").split(",")
        if f[0] == "02":
            as_of = datetime.strptime(f[4], "%y%m%d").date()
        elif f[0] == "03":
            account = f[1]
        elif f[0] == "16":
            code, amount, bank_ref, cust_ref = f[1], cents(f[2]), f[4], f[5]
            text = " ".join(cont)
            if code == "115":
                lockbox_deposit += amount
                continue
            r = Receipt(ref=bank_ref, channel="WIRE" if code == "195" else "ACH", amount=amount,
                        value_date=as_of, customer_ref=cust_ref, source=rel(path), lines=raw)
            if m := re.search(r"ORIG CO NAME:(.+?) ORIG ID:(\d+)", text):
                r.payer_text, r.ach_id = m.group(1).strip(), m.group(2)
            if m := re.search(r"WIRE IN ORG:(.+?) (?:ORG ACCT|ORG BK|OBI)", text):
                r.payer_text = m.group(1).strip()
            if m := re.search(r"ORG ACCT:(\d+)", text):
                r.account = m.group(1)
            if m := re.search(r"ORG BK:(\d{9})\b", text):
                r.routing = m.group(1)
            if m := re.search(r"TRACE#:(\d+)", text):
                r.trace = m.group(1)
            for m in re.finditer(r"OBI:(?:/INV/|INV )(\d+)", text):
                r.refs.append({"xblnr": m.group(1), "amount": None, "source": "wire payment details (OBI)"})
            for m in re.finditer(r"RMR\*IV\*(\d+)\*PI\*([\d.]+)", text):
                r.refs.append({"xblnr": m.group(1), "amount": Decimal(m.group(2)), "source": "ACH addenda"})
            if m := re.search(r"INSTR AMT:([A-Z]{3}) ([\d.]+)", text):
                r.instructed = {"ccy": m.group(1), "amount": Decimal(m.group(2))}
                if m2 := re.search(r"EXCH RATE:([\d.]+)", text):
                    r.instructed["rate"] = Decimal(m2.group(1))
                if m2 := re.search(r"CHGS:(\w+)", text):
                    r.instructed["charges"] = m2.group(1)
            receipts.append(r)
    return receipts, lockbox_deposit


def parse_lockbox(path: Path) -> tuple[list[Receipt], Decimal, date]:
    receipts, total, dep = [], Decimal(0), date(2000, 1, 1)
    for line in path.read_text(encoding="utf-8").splitlines():
        t = line[:1]
        if t == "5":
            dep = datetime.strptime(line[14:20], "%y%m%d").date()
        elif t == "6":
            r = Receipt(ref=f"LBX-{line[1:4]}-{line[4:7]}", channel="LOCKBOX", amount=cents(line[7:17]),
                        value_date=dep, routing=line[17:26], account=line[26:36].lstrip("0"),
                        customer_ref=line[36:46].lstrip("0"), payer_text=line[46:80].strip(),
                        source=rel(path), lines=[line])
            receipts.append(r)
        elif t == "4" and receipts:
            receipts[-1].lines.append(line)
            receipts[-1].refs.append({"xblnr": line[11:27].strip(), "amount": cents(line[27:37]),
                                      "source": "lockbox remittance stub"})
        elif t == "8":
            total = cents(line[24:34])
    return receipts, total, dep


# --------------------------------------------------------------- remittances

@dataclass
class Remittance:
    source: str
    channel: str                 # email, edi820, camt054, portal
    sender: str                  # email domain, EDI sender ID, portal name
    received: date
    refs: list                   # payment references that can join to a receipt
    total: Decimal | None
    lines: list                  # [{xblnr, gross, paid, deduction, code, note}]
    display_name: str = ""
    on_behalf_of: str = ""
    payer_account: tuple = ()
    page: tuple = ()             # (page, of)
    asks_bank_change: bool = False
    deduction_ref: str = ""
    raw: list = field(default_factory=list)
    text: str = ""               # message body, for an optional model-based extractor


def parse_email(path: Path) -> Remittance:
    text = path.read_text(encoding="utf-8")
    head, _, body = text.partition("\n\n")
    hdr = dict(l.split(": ", 1) for l in head.splitlines() if ": " in l)
    m = re.match(r"(.*?)\s*<[^@]+@([^>]+)>", hdr.get("From", ""))
    name, domain = (m.group(1).strip(), m.group(2).lower()) if m else ("", "")
    received = parsedate_to_datetime(hdr["Date"]).date()
    refs = re.findall(r"(?:Payment Ref|Payment|Trace)\s*:?\s*(?:ACH-)?([A-Z0-9]{5,})", text)
    refs += re.findall(r"ACH-(\d+)", text)
    total = None
    if m := re.search(r"(?:Total Payment|Amount|Net Paid|USD)\s*:?\s*\$?\s*(" + MONEY.pattern + ")", body):
        total = money(m.group(1))
    lines = []
    for l in body.splitlines():
        if m := re.match(r"\s*(\d{8})\b(.*)", l):
            amounts = [money(a) for a in MONEY.findall(m.group(2))]
            if amounts:
                lines.append({"xblnr": m.group(1), "gross": amounts[0], "paid": amounts[-1],
                              "note": "PARTIAL" if "PARTIAL" in l.upper() else ""})
    for m in re.finditer(r"settles invoice (\d{8})", body):
        lines.append({"xblnr": m.group(1), "gross": total, "paid": total, "note": ""})
    page = ()
    if m := re.search(r"Page (\d+) of (\d+)", text, re.I):
        page = (int(m.group(1)), int(m.group(2)))
    asks_bank_change = bool(re.search(r"(bank|banking|routing).{0,60}(changed|update)|send any refunds", body, re.I | re.S))
    return Remittance(source=rel(path), channel="email", sender=domain, received=received, refs=sorted(set(refs)),
                      total=total, lines=lines, display_name=name, page=page,
                      asks_bank_change=asks_bank_change, text=body, raw=[f"From: {hdr.get('From', '')}", f"Subject: {hdr.get('Subject', '')}"])


def parse_edi820(path: Path) -> Remittance:
    segs = [s.strip().split("*") for s in path.read_text(encoding="utf-8").split("~") if s.strip()]
    rem = Remittance(source=rel(path), channel="edi820", sender="", received=date(2000, 1, 1), refs=[], total=None, lines=[])
    for s in segs:
        tag = s[0]
        if tag == "ISA":
            rem.sender = s[6].strip()
        elif tag == "BPR":
            rem.total = Decimal(s[2])
            rem.payer_account = (s[7], s[9])
        elif tag == "TRN":
            rem.refs.append(s[2])
        elif tag == "DTM" and s[1] == "097":
            rem.received = datetime.strptime(s[2], "%Y%m%d").date()
        elif tag == "N1" and s[1] == "PR":
            rem.display_name = s[2]
        elif tag == "NM1" and s[1] == "BY":
            rem.on_behalf_of = s[3]
        elif tag == "RMR":
            rem.lines.append({"xblnr": s[2], "paid": Decimal(s[4]), "gross": Decimal(s[5]) if len(s) > 5 else Decimal(s[4]),
                              "deduction": Decimal(0), "code": "", "note": ""})
        elif tag == "REF" and s[1] == "CR":
            rem.deduction_ref = s[2]
            if rem.lines:
                rem.lines[-1]["note"] = s[3] if len(s) > 3 else ""
        elif tag == "ADX" and rem.lines:
            rem.lines[-1]["deduction"] = -Decimal(s[1])
            rem.lines[-1]["code"] = s[2]
    rem.raw = ["*".join(s) for s in segs if s[0] in ("BPR", "TRN", "N1", "NM1", "RMR", "REF", "ADX")]
    return rem


def parse_camt054(path: Path) -> list[Remittance]:
    ns = {"c": "urn:iso:std:iso:20022:tech:xsd:camt.054.001.08"}
    root = ET.parse(path).getroot()
    out = []
    for ntry in root.iterfind(".//c:Ntry", ns):
        g = lambda p: (ntry.findtext(p, namespaces=ns) or "").strip()
        lines = []
        for doc in ntry.iterfind(".//c:RmtInf/c:Strd", ns):
            lines.append({"xblnr": doc.findtext(".//c:RfrdDocInf/c:Nb", namespaces=ns),
                          "gross": Decimal(doc.findtext(".//c:DuePyblAmt", namespaces=ns)),
                          "paid": Decimal(doc.findtext(".//c:RmtdAmt", namespaces=ns)), "note": ""})
        out.append(Remittance(
            source=rel(path), channel="camt054", sender="bank (ISO 20022)",
            received=datetime.strptime(g("c:BookgDt/c:Dt"), "%Y-%m-%d").date(),
            refs=[g("c:AcctSvcrRef"), g(".//c:EndToEndId")], total=Decimal(g("c:Amt")), lines=lines,
            display_name=g(".//c:Dbtr/c:Pty/c:Nm"), on_behalf_of=g(".//c:UltmtDbtr/c:Pty/c:Nm"),
            payer_account=(g(".//c:DbtrAgt//c:MmbId"), g(".//c:DbtrAcct//c:Id"))))
    return out


def parse_portal(path: Path) -> list[Remittance]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    by_payment: dict[str, list] = {}
    for r in rows:
        by_payment.setdefault(r["Payment Number"], []).append(r)
    out = []
    portal = re.sub(r"^\d{8}-\d{4}_", "", path.name).split("_")[0]   # drop a service arrival-time prefix
    for pay, rs in by_payment.items():
        out.append(Remittance(
            source=rel(path), channel="portal", sender=f"{portal} supplier portal",
            received=datetime.strptime(rs[0]["Payment Date"], "%m/%d/%Y").date(), refs=[pay],
            total=money(rs[0]["Payment Amount"]),
            lines=[{"xblnr": r["Invoice Number"], "gross": money(r["Invoice Amount"]), "paid": money(r["Amount Paid"]), "note": ""} for r in rs]))
    return out


@dataclass
class Inbox:
    receipts: list
    remittances: list
    lockbox_deposit: Decimal
    lockbox_file_total: Decimal

    @classmethod
    def load(cls) -> "Inbox":
        bank = DATA / "bank"
        op, deposit = parse_bai2(next((bank / "bai2").glob("*.bai2")))
        lbx, lbx_total, _ = parse_lockbox(next((bank / "lockbox").glob("*.lbx")))
        rems: list[Remittance] = []
        rems += [parse_email(p) for p in sorted((bank / "remittances").glob("*.eml"))]
        rems += [parse_edi820(p) for p in sorted((bank / "edi820").glob("*.edi"))]
        for p in sorted((bank / "camt054").glob("*.xml")):
            rems += parse_camt054(p)
        for p in sorted((bank / "portal").glob("*.csv")):
            rems += parse_portal(p)
        receipts = lbx + op
        gap = deposit - lbx_total
        if gap:
            receipts.append(Receipt(ref="LBX-GAP", channel="LOCKBOX_GAP", amount=gap, value_date=lbx[0].value_date,
                                    payer_text="(not in lockbox file)", source="BAI2 115 deposit vs lockbox file total"))
        return cls(receipts, rems, deposit, lbx_total)
