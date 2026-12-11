"""Simulation-only data that sits around the 21-scenario test pack.

The test pack in data/ contains only receipts that standard SAP processing
could not clear. A real morning also has clean receipts that SAP clears on its
own. This module writes a second lockbox transmission and a second BAI2
statement full of clean payments, plus the open invoices they pay, so the
control room shows SAP standard clearing first and the agent working only the
leftovers. Nothing here changes the files in data/.
"""
from __future__ import annotations

from pathlib import Path

LOCKBOX_NO = 7742
LOCKBOX_DDA = "4410098813"
DAY = "261208"

# (customer, routing, account, payer name as printed, [(invoice, amount)])
CLEAN_CHECKS = [
    ("100345", "021000021", "992810041", "TRI-COUNTY FARM SUPPLY COOPERATIVE", [("90014101", "14317.29"), ("90014102", "6083.17")]),
    ("100892", "091000019", "883019283", "BAYSIDE GROCERS INC", [("90021101", "27645.38")]),
    ("100720", "061000104", "112049281", "KEYSTONE FOODSERVICE DISTRIBUTION", [("90045101", "11872.06")]),
    ("100560", "042000013", "553820017", "HARBOR GRILL GROUP INC", [("90052101", "9431.55"), ("90052102", "3317.92")]),
    ("100820", "051000017", "410029931", "VALLEY FOODS WHOLESALE INC", [("90081101", "5264.81")]),
    ("100346", "021000021", "992810077", "SHENANDOAH GRAIN & FEED LLC", [("90015101", "7718.44")]),
]
# A clean ACH with invoice numbers in the addenda, on the operating account
CLEAN_ACH = [("100810", "VALLEY FRESH MKT", "1620000381", "064000017300118", [("90071101", "16420.33")], "FLB26120800301")]


def cents(v: str) -> int:
    return int(round(float(v) * 100))


def open_items() -> list[dict]:
    """Invoices the clean payments settle. They exist only in the simulation's SAP."""
    rows, n = [], 0
    for kunnr, *_rest, invoices in CLEAN_CHECKS:
        for x, amt in invoices:
            n += 1
            rows.append(item(kunnr, x, amt, n))
    for kunnr, _name, _id, _trace, invoices, _ref in CLEAN_ACH:
        for x, amt in invoices:
            n += 1
            rows.append(item(kunnr, x, amt, n))
    return rows


def item(kunnr, xblnr, amount, n):
    return {"BUKRS": "1000", "KUNNR": kunnr, "GJAHR": "2026", "BELNR": f"18000090{n:02}", "BUZEI": "001", "BLART": "RV",
            "BLDAT": "2026-11-17", "ZFBDT": "2026-11-17", "ZTERM": "NT30", "DUE_DATE": "2026-12-17", "XBLNR": xblnr,
            "WRBTR": f"{float(amount):.2f}", "WAERS": "USD", "SHKZG": "S", "SGTXT": "Clean invoice (simulation)"}


def lockbox_file() -> str:
    pad = lambda s: s.ljust(80)
    recs = [pad(f"100RIDGELINE FLBKUS33  {DAY}0530"), pad(f"2RIDGELINE FLBKUS33  {DAY}"),
            pad(f"5001{LOCKBOX_NO:010}{DAY}RIDGELINE FLBKUS33")]
    total = 0
    for i, (_k, routing, account, payer, invoices) in enumerate(CLEAN_CHECKS, 1):
        amt = sum(cents(a) for _, a in invoices)
        total += amt
        recs.append(pad(f"6001{i:03}{amt:010}{routing:9}{account:0>10}{5520000 + i:010}{payer:<34}"))
        for j, (x, a) in enumerate(invoices, 1):
            recs.append(pad(f"4001{i:03}601{j}{x:<16}{cents(a):010}"))
    n = len(CLEAN_CHECKS)
    recs.append(pad(f"7001{LOCKBOX_NO:010}{DAY}{n:03}{total:010}"))
    recs.append(pad(f"8000{LOCKBOX_NO:010}{DAY}{n:04}{total:010}"))
    recs.append(pad(f"9{len(recs) + 1:06}"))
    return "\n".join(recs) + "\n", total


def bai2_file(lockbox_total: int) -> str:
    ach = []
    op_total = 0
    for _k, name, orig_id, trace, invoices, ref in CLEAN_ACH:
        amt = sum(cents(a) for _, a in invoices)
        op_total += amt
        addenda = " ".join(f"RMR*IV*{x}*PI*{a}" for x, a in invoices)
        ach += [f"16,165,{amt},0,{ref},,/",
                f"88,ORIG CO NAME:{name} ORIG ID:{orig_id} SEC:CCD ENTRY DESCR:VENDOR PAY",
                f"88,TRACE#:{trace} ADDENDA:{addenda}\\"]
    lines = [f"01,FLBKUS33,RIDGELINE,{DAY},0614,2,,,2/", f"02,RIDGELINE,FLBKUS33,1,{DAY},0614,USD,2/",
             f"03,{LOCKBOX_DDA},USD,010,0,,,015,{lockbox_total},,,100,{lockbox_total},1,,400,0,0,/",
             f"16,115,{lockbox_total},0,LBX{LOCKBOX_NO:07}{DAY}0001,,/",
             f"88,LOCKBOX {LOCKBOX_NO:07} DEPOSIT BATCH 001 {len(CLEAN_CHECKS)} ITEMS DETAIL IN LOCKBOX TRANSMISSION",
             f"49,{lockbox_total},4/",
             f"03,4410098821,USD,010,0,,,015,{op_total},,,100,{op_total},{len(CLEAN_ACH)},,400,0,0,/", *ach,
             f"49,{op_total},{len(ach) + 2}/"]
    n = len(lines) + 2
    lines += [f"98,{lockbox_total + op_total},2,{n - 2}/", f"99,{lockbox_total + op_total},1,{n}/"]
    return "\n".join(lines) + "\n"


def write(folder: Path) -> dict:
    """Writes the simulation files and returns their paths."""
    folder.mkdir(parents=True, exist_ok=True)
    lbx, total = lockbox_file()
    p1 = folder / f"lockbox_{LOCKBOX_NO:07}_20261208.lbx"
    p2 = folder / "statement_20261208_acct2.bai2"
    p1.write_text(lbx, encoding="utf-8")
    p2.write_text(bai2_file(total), encoding="utf-8")
    return {"lockbox": p1, "bai2": p2}
