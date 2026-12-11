"""The four inbound interfaces, and the day plan that feeds them.

Each interface is a folder. In production the same folders are filled by a
bank SFTP job, an EDI translator, a mailbox reader and a portal download job.
Here you can fill them three ways: the day plan's schedule, a Push button in the
control room, or by dropping a file into the folder in Explorer.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent.sources import DATA, ROOT

RUNTIME = Path(os.environ.get("LOCKBOX_RUNTIME") or ROOT / "runtime")
SIM = RUNTIME / "sim-files"


@dataclass(frozen=True)
class Interface:
    key: str
    name: str
    real_world: str
    accepts: tuple

    @property
    def inbound(self) -> Path:
        return RUNTIME / "interfaces" / self.key / "inbound"

    @property
    def processed(self) -> Path:
        return RUNTIME / "interfaces" / self.key / "processed"


INTERFACES = {
    "bank": Interface("bank", "Bank connection", "Host-to-host SFTP or SAP Multi-Bank Connectivity: BAI2, lockbox, camt.054", (".bai2", ".lbx", ".xml")),
    "edi": Interface("edi", "EDI 820", "Copies of inbound 820s from the EDI translator (or REMADV IDocs)", (".edi", ".x12", ".txt")),
    "mailbox": Interface("mailbox", "AR remittance mailbox", "Shared mailbox read through Microsoft Graph or IMAP, read-only", (".eml",)),
    "portal": Interface("portal", "Supplier portals", "Scheduled download or manual upload of each customer portal's export", (".csv",)),
}


@dataclass(frozen=True)
class Delivery:
    id: str
    at: datetime          # scheduled arrival, company time (US Central)
    interface: str
    source: Path
    label: str


def T(day, hhmm):
    return datetime(2026, 12, day, int(hhmm[:2]), int(hhmm[2:]))


def day_plan() -> list[Delivery]:
    b = DATA / "bank"
    plan = [
        ("edi-northfield", T(8, "0410"), "edi", b / "edi820" / "northfield_820_20261208.edi", "Northfield Markets EDI 820 remittance"),
        ("edi-apex", T(8, "0420"), "edi", b / "edi820" / "apex_for_harborgrill_820_20261208.edi", "Apex Payment Services 820, paying for Harbor Grill"),
        ("lbx-7742", T(8, "0530"), "bank", SIM / "lockbox_0007742_20261208.lbx", "Lockbox 0007742 transmission: 6 clean cheques"),
        ("lbx-7741", T(8, "0545"), "bank", b / "lockbox" / "lockbox_0007741_20261208.lbx", "Lockbox 0007741 transmission: 6 cheques"),
        ("bai2-acct2", T(8, "0614"), "bank", SIM / "statement_20261208_acct2.bai2", "BAI2 statement, lockbox 0007742 account + 1 ACH"),
        ("bai2-main", T(8, "0615"), "bank", b / "bai2" / "statement_20261208.bai2", "BAI2 statement, lockbox 0007741 + operating account"),
        ("camt054", T(8, "0620"), "bank", b / "camt054" / "camt054_4410098820_20261208.xml", "camt.054 wire notification with remittance"),
        ("eml-valleyfoods", T(8, "0921"), "mailbox", b / "remittances" / "valleyfoods_remit_20261208.eml", "Valley Foods Wholesale remittance email"),
        ("eml-bayside", T(8, "0942"), "mailbox", b / "remittances" / "bayside_remit_ACH-994102.eml", "Bayside Grocers remittance email (quotes PO numbers)"),
        ("eml-lookalike", T(8, "0958"), "mailbox", b / "remittances" / "northfield_lookalike_remit_20261208.eml", "Email from northfie1d-markets.example"),
        ("eml-keystone", T(8, "1005"), "mailbox", b / "remittances" / "keystone_remit_20261208.eml", "Keystone Foodservice remittance email"),
        ("portal-valleyfresh", T(8, "1130"), "portal", b / "portal" / "valleyfresh_portal_export_20261208.csv", "Valley Fresh Markets portal export (scheduled download)"),
        ("eml-harborgrill", T(11, "0717"), "mailbox", b / "remittances" / "harborgrill_remit_20261211.eml", "Harbor Grill remittance email, 3 days late"),
    ]
    return [Delivery(*p) for p in plan]


def kind_of(path: Path) -> str:
    s = path.suffix.lower()
    if s == ".lbx":
        return "lockbox"
    if s == ".bai2":
        return "bai2"
    if s == ".xml":
        return "camt054"
    if s in (".edi", ".x12") or (s == ".txt" and path.read_text(encoding="utf-8", errors="ignore").startswith("ISA")):
        return "edi820"
    if s == ".eml":
        return "email"
    if s == ".csv":
        return "portal"
    return "unknown"
