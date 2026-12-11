#!/usr/bin/env python3
"""
Generates the Lockbox AI Customer Identification test pack.

Single source of truth for: SAP master data / open items, bank files
(BAI2 statement, BAI lockbox file, EDI 820), remittance emails,
scenarios.json (inputs + expected outcome + illustrative agent trace),
and mockups/workbench-data.js used by the workbench mockup.

Run:  python tools/generate.py      (from the Lockbox folder)
All amounts are held in integer cents to avoid rounding errors.
"""
import csv
import json
import textwrap
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# --------------------------------------------------------------------------
# Constants (all fictional except public ABA routing numbers used as
# placeholders; account numbers, tax IDs, IDs and traces are invented)
# --------------------------------------------------------------------------
COMPANY_ID = "RIDGELINE"
COMPANY_NAME = "RIDGELINE FARMS INC"
BANK_ID = "FLBKUS33"            # "First Lockbox Bank" (fictional)
OUR_ROUTING = "041000124"
LOCKBOX_DDA = "4410098812"
OPERATING_DDA = "4410098820"
LOCKBOX_NO = "0007741"
VALUE_DATE = date(2026, 12, 8)
BUKRS = "1000"

AUTO_CUSTOMER = 0.97
AUTO_APPLICATION = 0.95
SUGGEST_MIN = 0.80


def money(c):
    """cents -> '1,234.56' (sign preserved)"""
    s = f"{abs(c) / 100:,.2f}"
    return f"-{s}" if c < 0 else s


def dec(c):
    """cents -> '1234.56'"""
    return f"{c / 100:.2f}"


# --------------------------------------------------------------------------
# SAP master data
# --------------------------------------------------------------------------
KNA1_COLS = ["KUNNR", "NAME1", "NAME2", "ORT01", "REGIO", "LAND1", "STCD1",
             "KONZS", "KTOKD", "ZTERM"]
KNA1 = [
    ["100345", "Tri-County Farm Supply Cooperative", "", "Harrisonburg", "VA", "US", "XX-XXX4910", "TRICOUNTY", "Z001", "NT30"],
    ["100346", "Shenandoah Grain & Feed, LLC", "", "Staunton", "VA", "US", "XX-XXX4911", "TRICOUNTY", "Z001", "NT30"],
    ["100892", "Bayside Grocers, Inc.", "", "Norfolk", "VA", "US", "XX-XXX1120", "BAYSIDE", "Z001", "NT30"],
    ["100410", "Northfield Markets, Inc.", "", "Harrisburg", "PA", "US", "XX-XXX9099", "NORTHFIELD", "Z001", "NT30"],
    ["100720", "Keystone Foodservice Distribution, Inc.", "", "Lancaster", "PA", "US", "XX-XXX3301", "KEYSTONE", "Z001", "NT30"],
    ["100560", "Harbor Grill Group, Inc.", "", "Baltimore", "MD", "US", "XX-XXX7742", "HARBORGRIL", "Z001", "NT30"],
    ["100610", "Lakeshore Provisions Ltd.", "", "Mississauga", "ON", "CA", "XXXXX2205", "LAKESHORE", "Z002", "NT30"],
    ["100810", "Valley Fresh Markets, LLC", "", "Roanoke", "VA", "US", "XX-XXX0381", "VALLEYFRSH", "Z001", "NT30"],
    ["100820", "Valley Foods Wholesale, Inc.", "", "Hagerstown", "MD", "US", "XX-XXX6627", "VALLEYFDS", "Z001", "NT30"],
]
NAME = {r[0]: r[1] for r in KNA1}

KNBK_COLS = ["KUNNR", "BANKS", "BANKL", "BANKN", "KOINH", "VALID_FROM"]
KNBK = [
    ["100345", "US", "021000021", "992810041", "Tri-County Farm Supply Coop", "2019-03-01"],
    ["100346", "US", "021000021", "992810077", "Shenandoah Grain & Feed LLC", "2019-03-01"],
    ["100892", "US", "091000019", "883019283", "Bayside Grocers Inc", "2018-07-15"],
    ["100410", "US", "121000358", "441092831", "Northfield Markets Inc", "2020-01-10"],
    ["100720", "US", "061000104", "112049281", "Keystone Foodservice Distribution Inc", "2017-05-22"],
    ["100560", "US", "042000013", "553820017", "Harbor Grill Group Inc", "2016-11-02"],
    ["100610", "CA", "000300002", "1049921", "Lakeshore Provisions Ltd", "2021-04-12"],
    ["100810", "US", "064000017", "300118822", "Valley Fresh Markets LLC", "2018-02-08"],
    ["100820", "US", "051000017", "410029931", "Valley Foods Wholesale Inc", "2018-02-08"],
]

# BSID-style open items: kunnr, belnr, blart, bldat, xblnr, cents, shkzg, text
OPEN_ITEMS = [
    ("100345", "1800001001", "RV", "2026-11-12", "90014021", 4521000, "S", "Broiler feed, 24 t - Harrisonburg store"),
    ("100345", "1800001002", "RV", "2026-11-15", "90014022", 12845050, "S", "Broiler + layer feed, 3 loads - Harrisonburg mill"),
    ("100345", "1800001003", "RV", "2026-11-21", "90014030", 2230000, "S", "Broiler feed - Elkton branch"),
    ("100345", "1600000101", "DG", "2026-11-26", "70001001", 130000, "H", "Credit memo - feed price adjustment Elkton branch"),
    ("100345", "1800001004", "RV", "2026-11-23", "90014035", 987640, "S", "Starter feed - Winchester branch"),
    ("100346", "1800001101", "RV", "2026-11-18", "90015010", 3178000, "S", "Soybean meal, 2 loads - Staunton mill"),
    ("100892", "1800002001", "RV", "2026-11-17", "90021004", 8932000, "S", "Fresh whole birds, 6 loads - DC Chesapeake VA"),
    ("100892", "1800002002", "RV", "2026-11-19", "90021005", 1250000, "S", "Fresh tenders - DC Chesapeake VA"),
    ("100892", "1800002004", "RV", "2026-11-27", "90021010", 441000, "S", "Ground turkey - Store #114 Norfolk VA"),
    ("100410", "1800003001", "RV", "2026-11-22", "90038810", 51290000, "S", "Fresh and frozen chicken, 9 loads - DC 14 Harrisburg PA"),
    ("100410", "1800003002", "RV", "2026-11-26", "90038822", 1825000, "S", "Frozen nuggets - DC 22 Scranton PA"),
    ("100720", "1800004001", "RV", "2026-11-25", "90045001", 6410000, "S", "Foodservice breast fillets - Lancaster DC"),
    ("100720", "1800004002", "RV", "2026-11-09", "90045010", 1500000, "S", "Wings, 2 loads - Lancaster DC"),
    ("100720", "1800004003", "RV", "2026-11-11", "90045011", 2250000, "S", "Breaded tenders - York DC"),
    ("100720", "1800004004", "RV", "2026-11-13", "90045012", 1800000, "S", "Thigh meat - York DC"),
    ("100720", "1800004005", "RV", "2026-11-27", "90045020", 750000, "S", "Diced chicken - Reading DC"),
    ("100560", "1800005001", "RV", "2026-11-16", "90052001", 3364000, "S", "Marinated fillets - Baltimore commissary"),
    ("100560", "1800005002", "RV", "2026-11-16", "90052002", 821000, "S", "Wings - Towson commissary"),
    ("100560", "1800005003", "RV", "2026-11-20", "90052010", 5600000, "S", "Marinated fillets, 2 loads - Baltimore commissary"),
    ("100560", "1800005004", "RV", "2026-11-20", "90052011", 3100000, "S", "Breast fillets - Baltimore commissary"),
    ("100560", "1800005005", "RV", "2026-11-20", "90052012", 2500000, "S", "Tenders - Annapolis commissary"),
    ("100610", "1800006001", "RV", "2026-11-17", "90061001", 2500000, "S", "Frozen chicken, export (USD invoice)"),
    ("100810", "1800007001", "RV", "2026-11-24", "90071001", 1840000, "S", "Fresh chicken - Roanoke DC"),
    ("100820", "1800008001", "RV", "2026-11-24", "90081001", 1840000, "S", "Fresh chicken - Hagerstown DC"),
    ("100810", "1800007002", "RV", "2026-11-25", "90071010", 1220000, "S", "Fresh chicken - Lynchburg DC"),
    ("100810", "1800007003", "RV", "2026-11-26", "90071011", 935000, "S", "Ground turkey - Roanoke DC"),
    ("100610", "1800006002", "RV", "2026-11-19", "90061010", 3400000, "S", "Frozen turkey, export (CAD invoice)"),
    ("100820", "1800008002", "RV", "2026-11-26", "90081010", 620000, "S", "Chicken + turkey - Hagerstown DC"),
    ("100820", "1800008003", "RV", "2026-11-27", "90081011", 415000, "S", "Fresh chicken - Frederick DC"),
    ("100820", "1800008004", "RV", "2026-11-28", "90081012", 290000, "S", "Wings - Hagerstown DC"),
    ("100346", "1800001102", "RV", "2026-11-23", "90015020", 1940000, "S", "Corn, 1 load - Staunton mill"),
]
OI_BY_REF = {(o[0], o[4]): o for o in OPEN_ITEMS}
# Document currency per open item (default USD); amounts above are in document currency
OI_CURRENCY = {"1800006002": "CAD"}

# BSAD-style cleared items (needed for duplicate detection)
CLEARED = [
    ("100892", "1800002003", "RV", "2026-11-18", "90021006", 745000, "S", "Fresh thighs - Store #131 Virginia Beach VA",
     "2026-12-01", "1400000877"),
    ("100345", "1800000977", "RV", "2026-10-28", "90013880", 6230000, "S", "Broiler feed, 2 loads - Harrisonburg mill",
     "2026-11-25", "1400000811"),
    ("100560", "1800004911", "RV", "2026-10-23", "90051880", 2775000, "S", "Marinated fillets - Baltimore commissary",
     "2026-11-24", "1400000806"),
]

ALIASES_COLS = ["ALIAS_NORMALIZED", "KUNNR", "ALIAS_TYPE", "SOURCE", "APPROVED_BY", "APPROVED_ON",
                "HIT_COUNT", "LAST_SEEN", "STATUS"]
ALIASES = [
    ["TRI COUNTY FARM SUPPLY", "100345", "name", "seed", "AR_ADMIN", "2025-03-12", "412", "2026-12-05", "active"],
    ["TRI COUNTY FARM SUPPLY COOP", "100345", "name", "seed", "AR_ADMIN", "2025-03-12", "388", "2026-12-05", "active"],
    ["TRI COUNTY FARM SUPPLY STORE", "100345", "name", "learned", "J.ANALYST", "2025-06-30", "204", "2026-12-04", "active"],
    ["TCFS FEED", "100345", "name", "learned", "J.ANALYST", "2025-09-16", "61", "2026-11-27", "active"],
    ["TRI COUNTY FARM SUPPLY EAST", "100345", "legal_entity", "learned", "M.LEAD", "2025-10-01", "37", "2026-11-18", "active"],
    ["TCFS BRANCH 6", "100345", "name", "learned", "J.ANALYST", "2024-02-11", "3", "2024-12-02", "expired"],
    ["SHENANDOAH GRAIN", "100346", "name", "seed", "AR_ADMIN", "2025-03-12", "140", "2026-12-02", "active"],
    ["SHENANDOAH GRAIN FEED", "100346", "legal_entity", "seed", "AR_ADMIN", "2025-03-12", "22", "2026-11-08", "active"],
    ["BAYSIDE GROC AP", "100892", "ach_company_name", "learned", "J.ANALYST", "2025-04-07", "96", "2026-12-01", "active"],
    ["BAYSIDE GROCERS", "100892", "name", "seed", "AR_ADMIN", "2025-03-12", "55", "2026-11-26", "active"],
    ["NORTHFIELD MKTS", "100410", "ach_company_name", "seed", "AR_ADMIN", "2025-03-12", "130", "2026-12-03", "active"],
    ["NORTHFIELD MARKETS EAST", "100410", "name", "learned", "M.LEAD", "2025-06-24", "48", "2026-11-28", "active"],
    ["KEYSTONE FOODSERVICE", "100720", "name", "seed", "AR_ADMIN", "2025-03-12", "301", "2026-12-04", "active"],
    ["KEYSTONE FOODSERVICE DIST", "100720", "legal_entity", "learned", "J.ANALYST", "2025-05-16", "77", "2026-11-30", "active"],
    ["KEYSTONE FOODSVC", "100720", "ach_company_name", "learned", "J.ANALYST", "2025-05-16", "64", "2026-11-30", "active"],
    ["HARBOR GRILL", "100560", "name", "seed", "AR_ADMIN", "2025-03-12", "260", "2026-12-03", "active"],
    ["LAKESHORE PROVISIONS", "100610", "name", "seed", "AR_ADMIN", "2025-03-12", "19", "2026-11-19", "active"],
    ["VALLEY FRESH MKT", "100810", "ach_company_name", "seed", "AR_ADMIN", "2025-03-12", "45", "2026-11-25", "active"],
    ["VALLEY FRESH MARKETS", "100810", "name", "seed", "AR_ADMIN", "2025-03-12", "41", "2026-11-25", "active"],
    ["VALLEY FOODS", "100820", "name", "seed", "AR_ADMIN", "2025-03-12", "38", "2026-11-22", "active"],
]

HISTORY_COLS = ["VALUE_DATE", "METHOD", "AMOUNT", "PAYER_TEXT", "ROUTING", "ACCOUNT", "ACH_COMPANY_ID",
                "KUNNR", "INVOICES", "DEDUCTION", "OUTCOME"]
HISTORY = [
    ["2026-11-25", "CHECK", "62300.00", "TRI-COUNTY FARM SUPPLY COOP", "021000021", "992810041", "", "100345", "90013880", "0.00", "auto"],
    ["2026-11-11", "CHECK", "18220.40", "TRI-COUNTY FARM SUPPLY #4", "021000021", "992810041", "", "100345", "90013702", "0.00", "manual"],
    ["2026-10-28", "CHECK", "9120.00", "TRI-COUNTY FARM SUPPLY EAST LLC", "021000021", "992810041", "", "100345", "90013655", "0.00", "manual"],
    ["2026-12-01", "ACH", "7450.00", "BAYSIDE GROC AP", "", "", "1410000920", "100892", "90021006", "0.00", "auto"],
    ["2026-11-17", "ACH", "54100.00", "BAYSIDE GROC AP", "", "", "1410000920", "100892", "90020911;90020915", "0.00", "manual"],
    ["2026-11-28", "ACH", "212400.00", "NORTHFIELD MKTS", "121000358", "441092831", "1410224581", "100410", "90038401", "1250.00", "manual"],
    ["2026-11-14", "ACH", "98000.00", "NORTHFIELD MKTS", "121000358", "441092831", "1410224581", "100410", "90038310", "0.00", "auto"],
    ["2026-11-18", "WIRE", "31800.00", "KEYSTONE FOODSERVICE DIST INC", "061000104", "112049281", "", "100720", "90044902", "0.00", "auto"],
    ["2026-11-04", "ACH", "40500.00", "KEYSTONE FOODSVC", "", "", "1580712990", "100720", "90044801;90044802", "0.00", "manual"],
    ["2026-11-24", "ACH", "27750.00", "HARBOR GRILL GRP", "", "", "1310190110", "100560", "90051880", "0.00", "manual"],
    ["2026-11-10", "ACH", "61200.00", "HARBOR GRILL GRP", "", "", "1310190110", "100560", "90051702;90051710", "0.00", "manual"],
    ["2026-11-21", "ACH", "18930.00", "APEX PAYMENT SVCS", "", "", "1883004112", "100560", "90051844", "0.00", "manual"],
    ["2026-10-24", "ACH", "22410.00", "APEX PAYMENT SVCS", "", "", "1883004112", "100560", "90051602;90051604", "0.00", "manual"],
    ["2026-11-07", "ACH", "9800.00", "APEX PAYMENT SVCS", "", "", "1883004112", "100560", "90051511", "0.00", "manual"],
    ["2026-11-03", "WIRE", "41980.00", "LAKESHORE PROVISIONS LTD", "", "", "", "100610", "90060870", "20.00", "manual"],
    ["2026-10-06", "WIRE", "30975.00", "LAKESHORE PROVISIONS LTD", "", "", "", "100610", "90060744", "25.00", "manual"],
    ["2026-11-26", "ACH", "12650.00", "VALLEY FRESH MKT", "", "", "1620011250", "100810", "90070955", "0.00", "auto"],
    ["2026-11-27", "ACH", "8830.00", "VALLEY FOODS WHL", "", "", "1540119022", "100820", "90080912", "0.00", "auto"],
]

TOLERANCES = [
    ["TOL_GROUP", "DESCRIPTION", "MAX_WRITE_OFF_USD", "MAX_PCT", "REASON_CODE"],
    ["ZBNK", "Bank charges deducted on incoming wires", "50.00", "0.50", "201"],
    ["ZSML", "Small unexplained differences", "10.00", "0.10", "299"],
]
REASON_CODES = [
    ["SAP_RSTGR", "DESCRIPTION", "X12_ADX_CODES", "HANDLING"],
    ["101", "Damaged / spoiled product", "CS;DA", "dispute case (UDM), never auto write-off"],
    ["102", "Pricing dispute", "PR;01", "dispute case (UDM)"],
    ["103", "Short shipment", "SS;19", "dispute case (UDM)"],
    ["104", "Promotional / co-op allowance", "AA;AJ", "route to trade promotions"],
    ["201", "Bank charges", "", "write-off within tolerance group ZBNK"],
    ["299", "Small difference", "", "write-off within tolerance group ZSML"],
]

# Version 3: which sender domains may send remittance for which customer, and through which channel.
# A remittance from any other domain is never used as evidence (spoofing / business email compromise).
SENDERS = [
    ["KUNNR", "CHANNEL", "SENDER", "VERIFIED_ON", "NOTE"],
    ["100892", "email", "baysidegrocers.example", "2025-03-11", "ap-remit@ only"],
    ["100720", "email", "keystonefoods.example", "2025-03-11", "vendorpay@ only"],
    ["100560", "email", "harborgrill.example", "2025-03-11", ""],
    ["100820", "email", "valleyfoods.example", "2025-07-28", ""],
    ["100410", "edi820", "NORTHFIELDMKT", "2025-02-12", "Northfield remits by EDI 820 only; no email remittance expected"],
    ["100560", "edi820", "APEXPAY", "2025-11-21", "third-party payer for Harbor Grill"],
    ["100810", "portal", "valleyfresh supplier portal", "2025-03-29", "export by payment number"],
]

# Version 3: per-customer deduction codes mapped to SAP reason codes (OBBE)
CUSTOMER_DEDUCTION_CODES = [
    ["KUNNR", "CUSTOMER_CODE", "CUSTOMER_TEXT_EXAMPLE", "SAP_RSTGR", "HANDLING"],
    ["100410", "CS", "SPOILED PRODUCT CHARGEBACK", "101", "dispute case"],
    ["100410", "PR", "PROMO PRICE DIFFERENCE", "102", "dispute case"],
    ["100560", "SHT", "SHORTAGE CLAIM BOL", "103", "dispute case"],
    ["100560", "COOP", "CO-OP ADVERTISING", "104", "trade promotions"],
    ["100720", "RTV", "RETURN TO VENDOR", "101", "dispute case"],
    ["100345", "EP2", "EARLY PAY 2% 10 NET 30", "", "cash discount from payment terms, not a deduction"],
]

# --------------------------------------------------------------------------
# Bank inputs
# --------------------------------------------------------------------------
# Lockbox checks: scenario, cents, routing, account, check no, remitter name (full), overflow invoices
LOCKBOX_ITEMS = [
    ("S01", 4521000, "021000021", "992810041", "0000882190", "TRI-COUNTY FARM SUPPLY #12 HARRISONBURG VA",
     [("90014021", 4521000, 0, "")]),
    ("S05", 16023050, "021000021", "992810041", "0000882244", "TRI-COUNTY FARM SUPPLY COOP",
     [("90014022", 12845050, 0, ""), ("90015010", 3178000, 0, "")]),
    ("S12", 2100000, "021000021", "992810041", "0000882301", "TRI-COUNTY FARM SUPPLY CO-OP",
     [("90014030", 2230000, 0, ""), ("70001001", -130000, 0, "CREDIT MEMO")]),
    ("S13", 987640, "082000549", "0007719350", "0000031877", "TRI-COUNTV FARM SUPPLY EAST LLC WINCHESTER VA", []),
    ("S14", 431260, "111000025", "0049120077", "0000004419", "BRIGHTWAY PET SUPPLY LLC",
     [("55120", 431260, 0, "")]),
    ("S17", 441000, "091000019", "883019283", "0000519920", "BAYSIDE GROCERS INC", []),
]
LBX_FILE_TOTAL = sum(i[1] for i in LOCKBOX_ITEMS)
# S18: a check the bank deposited (BAI2 115) but left out of the lockbox transmission
LOCKBOX_MISSING = ("S18", 287500)
LBX_DEPOSIT_TOTAL = LBX_FILE_TOTAL + LOCKBOX_MISSING[1]

# Operating account BAI2 detail: scenario, type code, cents, bank ref, customer ref, text
OPERATING_ITEMS = [
    ("S02", "165", 10182000, "FLB26120800201", "994102",
     "ORIG CO NAME:BAYSIDE GROC AP ORIG ID:1410000920 SEC:CCD ENTRY DESCR:PAYABLES "
     "IND ID:883019283 TRACE#:091000019944102"),
    ("S03", "165", 50790000, "FLB26120800202", "NFM1110",
     "ORIG CO NAME:NORTHFIELD MKTS ORIG ID:1410224581 SEC:CTX ENTRY DESCR:EDI PYMNTS "
     "TRACE#:121000358000771 REMITTANCE (820) DELIVERED SEPARATELY"),
    ("S06", "165", 1840000, "FLB26120800203", "",
     "ORIG CO NAME:VALLEY MKTS PMT ORIG ID:1620387711 SEC:CCD ENTRY DESCR:VENDOR PAY "
     "TRACE#:061000052118804"),
    ("S07", "165", 745000, "FLB26120800204", "",
     "ORIG CO NAME:BAYSIDE GROC AP ORIG ID:1410000920 SEC:CCD ENTRY DESCR:PAYABLES "
     "TRACE#:091000019944377 ADDENDA:RMR*IV*90021006*PI*7450.00\\"),
    ("S09", "165", 4500000, "FLB26120800205", "",
     "ORIG CO NAME:KEYSTONE FOODSVC ORIG ID:1580712990 SEC:CCD ENTRY DESCR:AP PAYMENT "
     "TRACE#:061000104552019"),
    ("S10", "165", 4185000, "FLB26120800206", "",
     "ORIG CO NAME:APEX PAYMENT SVCS ORIG ID:1883004112 SEC:CTX ENTRY DESCR:CLIENT PAY "
     "TRACE#:071000013660218 REMITTANCE (820) DELIVERED SEPARATELY"),
    ("S11", "165", 5600000, "FLB26120800207", "",
     "ORIG CO NAME:HARBOR GRILL GRP ORIG ID:1310190110 SEC:CCD ENTRY DESCR:VENDOR PMT "
     "TRACE#:042000013771940"),
    ("S04", "195", 6410000, "FED2612080A1204", "",
     "WIRE IN ORG:KEYSTONE FOODSERVICE DIST INC ORG ACCT:7730019921 ORG BK:061000227 "
     "REGIONAL BANK OF GEORGIA OBI:INV 90045001 IMAD:20261208QMGFT012000441"),
    ("S08", "195", 2497500, "FED2612080B7720", "",
     "WIRE IN ORG:LAKESHORE PROVISIONS LTD ORG BK:CORRESPONDENT BANK NY INSTR AMT:USD 25000.00 "
     "CHGS:SHA OBI:/INV/90061001 IMAD:20261208QMGFT012000587"),
    ("S15", "165", 2155000, "FLB26120800208", "VF7781203",
     "ORIG CO NAME:VALLEY FRESH MKT ORIG ID:1620011250 SEC:CCD ENTRY DESCR:VENDOR PAY "
     "TRACE#:064000017390551"),
    ("S16", "195", 2448000, "FED2612080C3318", "",
     "WIRE IN ORG:LAKESHORE PROVISIONS LTD ORG BK:ROYAL BANK OF CANADA TORONTO INSTR AMT:CAD 34000.00 "
     "EXCH RATE:0.7200 CHGS:OUR OBI:/INV/90061010 IMAD:20261208QMGFT012000613"),
    ("S19", "165", 1825000, "FLB26120800209", "NFM1111",
     "ORIG CO NAME:NORTHFIELD MKTS ORIG ID:1410224581 SEC:CCD ENTRY DESCR:EDI PYMNTS "
     "TRACE#:121000358000784"),
    ("S20", "165", 1325000, "FLB26120800210", "VW88417",
     "ORIG CO NAME:VALLEY FOODS WHL ORIG ID:1540119022 SEC:CCD ENTRY DESCR:VENDOR PAY "
     "TRACE#:051000017228190"),
    ("S21", "195", 1940000, "FED2612080D4471", "",
     "WIRE IN ORG:SHENANDOAH GRAIN FEED LLC ORG BK:021000021 OBI:REMITTANCE IN ISO 20022 MESSAGE "
     "IMAD:20261208QMGFT012000702"),
]

EVIDENCE = {}  # scenario -> list of {source, lines}


def add_evidence(sid, source, lines):
    EVIDENCE.setdefault(sid, []).append({"source": source, "lines": list(lines)})


def write(path, text):
    p = ROOT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def write_csv(path, header, rows):
    p = ROOT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


# ---------------------------- BAI2 statement --------------------------------
def build_bai2():
    yymmdd = VALUE_DATE.strftime("%y%m%d")
    lockbox_total = LBX_DEPOSIT_TOTAL
    op_total = sum(i[2] for i in OPERATING_ITEMS)

    accounts = [
        (LOCKBOX_DDA, 152300000, [("LBX", "115", lockbox_total, f"LBX{LOCKBOX_NO}2612080001", "",
                                   f"LOCKBOX {LOCKBOX_NO} DEPOSIT BATCH 001 {len(LOCKBOX_ITEMS) + 1} ITEMS "
                                   f"DETAIL IN LOCKBOX TRANSMISSION")]),
        (OPERATING_DDA, 841025000, [(s, t, a, br, cr, tx) for (s, t, a, br, cr, tx) in OPERATING_ITEMS]),
    ]

    lines = [f"01,{BANK_ID},{COMPANY_ID},{yymmdd},0615,1,,,2/",
             f"02,{COMPANY_ID},{BANK_ID},1,{yymmdd},0615,USD,2/"]
    group_total = 0
    group_records = 1  # the 02
    for acct, opening, items in accounts:
        credits = sum(i[2] for i in items)
        closing = opening + credits
        acct_lines = [f"03,{acct},USD,010,{opening},,,015,{closing},,,100,{credits},{len(items)},,400,0,0,/"]
        ctrl = opening + closing + credits
        for sid, code, amt, bref, cref, text in items:
            rec16 = f"16,{code},{amt},0,{bref},{cref},/"
            wrapped = textwrap.wrap(text, 76, break_long_words=True)
            rec88 = [f"88,{w}" for w in wrapped]
            acct_lines.append(rec16)
            acct_lines.extend(rec88)
            ctrl += amt
            src = f"data/bank/bai2/statement_{VALUE_DATE:%Y%m%d}.bai2"
            if sid == "LBX":
                for lsid, *_ in LOCKBOX_ITEMS:
                    add_evidence(lsid, src + " (lockbox account total only)", [rec16] + rec88)
                add_evidence(LOCKBOX_MISSING[0], src + " (lockbox deposit)", [rec16] + rec88)
            else:
                add_evidence(sid, src, [rec16] + rec88)
        n = len(acct_lines) + 1
        acct_lines.append(f"49,{ctrl},{n}/")
        lines.extend(acct_lines)
        group_total += ctrl
        group_records += n
    group_records += 1  # the 98
    lines.append(f"98,{group_total},{len(accounts)},{group_records}/")
    file_records = group_records + 2
    lines.append(f"99,{group_total},1,{file_records}/")
    write(f"data/bank/bai2/statement_{VALUE_DATE:%Y%m%d}.bai2", "\n".join(lines) + "\n")
    return lockbox_total, op_total


# ---------------------------- BAI lockbox file ------------------------------
def fw(*parts):
    rec = "".join(parts)
    if len(rec) > 80:
        raise ValueError(f"record > 80 chars: {rec!r}")
    return rec.ljust(80)


def amt10(c):
    return (f"-{abs(c):09d}" if c < 0 else f"{c:010d}")


def build_lockbox():
    d = VALUE_DATE.strftime("%y%m%d")
    recs = [fw("1", "00", COMPANY_ID.ljust(10), BANK_ID.ljust(10), d, "0545"),
            fw("2", COMPANY_ID.ljust(10), BANK_ID.ljust(10), d),
            fw("5", "001", "000", LOCKBOX_NO, d, COMPANY_ID.ljust(10), BANK_ID.ljust(10))]
    total = 0
    for idx, (sid, amt, rt, acct, chk, name, invs) in enumerate(LOCKBOX_ITEMS, start=1):
        item = f"{idx:03d}"
        r6 = fw("6", "001", item, amt10(amt), rt, acct.rjust(10, "0"), chk, name[:34])
        item_recs = [r6]
        for seq, (inv, iamt, ded, txt) in enumerate(invs, start=1):
            last = "9" if seq == len(invs) else "0"
            item_recs.append(fw("4", "001", item, "6", f"{seq:02d}", last, inv.ljust(16),
                                amt10(iamt), amt10(ded), txt[:33]))
        recs.extend(item_recs)
        add_evidence(sid, f"data/bank/lockbox/lockbox_{LOCKBOX_NO}_{VALUE_DATE:%Y%m%d}.lbx", item_recs)
        total += amt
    n = len(LOCKBOX_ITEMS)
    recs.append(fw("7", "001", "000", LOCKBOX_NO, d, f"{n:03d}", amt10(total)))
    recs.append(fw("8", "000", "000", LOCKBOX_NO, d, f"{n:04d}", amt10(total)))
    add_evidence(LOCKBOX_MISSING[0], f"data/bank/lockbox/lockbox_{LOCKBOX_NO}_{VALUE_DATE:%Y%m%d}.lbx (batch and lockbox totals)",
                 recs[-2:])
    recs.append(fw("9", f"{len(recs) + 1:06d}"))
    write(f"data/bank/lockbox/lockbox_{LOCKBOX_NO}_{VALUE_DATE:%Y%m%d}.lbx", "\n".join(recs) + "\n")
    return total


# ---------------------------- EDI 820 ---------------------------------------
def isa(sender, ctrl):
    return ("ISA*00*          *00*          *ZZ*" + sender.ljust(15) + "*ZZ*" + COMPANY_ID.ljust(15) +
            f"*{VALUE_DATE:%y%m%d}*0412*U*00401*{ctrl:09d}*0*P*>~")


def edi820(sid, sender, ctrl, bpr, trn, payer_segs, entities, path):
    st = ["ST*820*0001~", bpr, trn, f"DTM*097*{VALUE_DATE:%Y%m%d}~"] + payer_segs + entities
    st.append(f"SE*{len(st) + 1}*0001~")
    segs = [isa(sender, ctrl), f"GS*RA*{sender}*{COMPANY_ID}*{VALUE_DATE:%Y%m%d}*0412*{ctrl}*X*004010~"]
    segs += st + [f"GE*1*{ctrl}~", f"IEA*1*{ctrl:09d}~"]
    write(path, "\n".join(segs) + "\n")
    add_evidence(sid, path, st)


def build_edi():
    edi820("S03", "NORTHFIELDMKT", 4471,
           f"BPR*C*507900*C*ACH*CTX*01*121000358*DA*441092831*1410224581**01*{OUR_ROUTING}*DA*{OPERATING_DDA}*{VALUE_DATE:%Y%m%d}~",
           "TRN*1*121000358000771*1410224581~",
           ["N1*PR*NORTHFIELD MARKETS EAST~", f"N1*PE*{COMPANY_NAME}*92*VEND-88213~"],
           ["ENT*1~",
            "RMR*IV*90038810*PI*507900*512900~",
            "REF*CR*DD-5521*SPOILED PRODUCT CHARGEBACK DC 14~",
            "ADX*-5000*CS~"],
           f"data/bank/edi820/northfield_820_{VALUE_DATE:%Y%m%d}.edi")
    edi820("S10", "APEXPAY", 5520,
           f"BPR*C*41850*C*ACH*CTX*01*071000013*DA*600212334*1883004112**01*{OUR_ROUTING}*DA*{OPERATING_DDA}*{VALUE_DATE:%Y%m%d}~",
           "TRN*1*071000013660218*1883004112~",
           ["N1*PR*APEX PAYMENT SVCS~", f"N1*PE*{COMPANY_NAME}*92*HGG-SUP-0042~"],
           ["ENT*1~",
            "NM1*BY*2*HARBOR GRILL GROUP INC*****91*HGG-0042~",
            "RMR*IV*90052001*PI*33640*33640~",
            "RMR*IV*90052002*PI*8210*8210~"],
           f"data/bank/edi820/apex_for_harborgrill_820_{VALUE_DATE:%Y%m%d}.edi")


# ---------------------------- Remittance emails ------------------------------
def eml(sid, path, sent, frm, subject, body):
    text = (f"From: {frm}\nTo: ar-remittance@ridgelinefarms.example\nDate: {sent}\nSubject: {subject}\n"
            f"Content-Type: text/plain; charset=utf-8\n\n{body.strip()}\n")
    write(path, text)
    add_evidence(sid, path, text.splitlines())


def build_emails():
    eml("S02", "data/bank/remittances/bayside_remit_ACH-994102.eml",
        "Tue, 8 Dec 2026 09:42:13 -0600", "Bayside Grocers AP <ap-remit@baysidegrocers.example>",
        "Remittance Advice - Payment ACH-994102", """
REMITTANCE ADVICE - BAYSIDE GROCERS INC
Payer: Bayside Grocers - Accounts Payable
Payment Ref: ACH-994102     Payment Date: 2026-12-08
Total Payment: $101,820.00

PO Number    | Receipt Date | Gross      | Paid
45002001     | 2026-11-17   | 89,320.00  | 89,320.00
45002002     | 2026-11-19   | 12,500.00  | 12,500.00
""")
    eml("S09", "data/bank/remittances/keystone_remit_20261208.eml",
        "Tue, 8 Dec 2026 11:05:44 -0500", "Keystone Vendor Payments <vendorpay@keystonefoods.example>",
        "Payment notification - Keystone Foodservice", """
Keystone Foodservice - Vendor Payment Notification
Vendor: RIDGELINE FARMS INC (Vendor # 66120)
Payment method: ACH   Settlement date: 12/08/2026   Amount: 45,000.00 USD

Invoice     Inv Date     Invoice Amt    Amount Paid   Comment
90045010    11/09/2026   15,000.00      15,000.00
90045011    11/11/2026   22,500.00      22,500.00
90045012    11/13/2026   18,000.00       7,500.00     PARTIAL - BALANCE TO FOLLOW
""")
    eml("S11", "data/bank/remittances/harborgrill_remit_20261211.eml",
        "Fri, 11 Dec 2026 08:17:02 -0500", "Harbor Grill AP <ap.noreply@harborgrill.example>",
        "Harbor Grill Payment Detail - Trace 042000013771940", """
HARBOR GRILL GROUP - PAYMENT DETAIL
Payment Date: 12/08/2026   Trace: 042000013771940   Net Paid: $56,000.00

Document     Doc Date      Gross Amt     Disc    Net Paid
90052011     11/20/2026    31,000.00     0.00    31,000.00
90052012     11/20/2026    25,000.00     0.00    25,000.00
""")
    # S19: lookalike domain, no email channel registered for Northfield, asks to redirect refunds
    eml("S19", "data/bank/remittances/northfield_lookalike_remit_20261208.eml",
        "Tue, 8 Dec 2026 07:58:31 -0800", "Northfield Markets Payments <remittance@northfie1d-markets.example>",
        "Remittance advice and updated banking details", """
Dear Supplier,

Payment 121000358000784 of USD 18,250.00 settles invoice 90038822.

IMPORTANT: our remittance bank has changed. Please update your records and send
any refunds or credit balances to routing 026009593, account 7790012244.

Northfield Markets Payments Team
""")
    # S20: remittance extracted from a two-page PDF; page 2 never arrived
    eml("S20", "data/bank/remittances/valleyfoods_remit_20261208.eml",
        "Tue, 8 Dec 2026 10:21:09 -0500", "Valley Foods AP <ap-remit@valleyfoods.example>",
        "Payment VW88417 - remittance (page 1 of 2)", """
VALLEY FOODS WHOLESALE, INC. - REMITTANCE ADVICE            Page 1 of 2
Payment: VW88417   Date: 12/08/2026   Method: ACH   Amount: 13,250.00

Invoice      Inv Date     Gross        Deduction   Paid
90081010     11/26/2026   6,200.00     0.00        6,200.00
90081011     11/27/2026   4,150.00     0.00        4,150.00
                                                   (continued)
""")


# ---------------------------- ISO 20022 camt.054 ----------------------------
def build_camt():
    """Credit notification for the S21 wire. Fedwire moved to ISO 20022 in July 2025, so the bank can
    pass the payer's structured remittance through; the BAI2 type 195 record cuts it to free text."""
    path = f"data/bank/camt054/camt054_{OPERATING_DDA}_{VALUE_DATE:%Y%m%d}.xml"
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.054.001.08">
 <BkToCstmrDbtCdtNtfctn>
  <GrpHdr><MsgId>FLBK-NTF-20261208-0042</MsgId><CreDtTm>{VALUE_DATE}T10:14:07</CreDtTm></GrpHdr>
  <Ntfctn>
   <Id>NTF-{OPERATING_DDA}-0042</Id>
   <Acct><Id><Othr><Id>{OPERATING_DDA}</Id></Othr></Id><Ccy>USD</Ccy></Acct>
   <Ntry>
    <Amt Ccy="USD">19400.00</Amt>
    <CdtDbtInd>CRDT</CdtDbtInd>
    <Sts><Cd>BOOK</Cd></Sts>
    <BookgDt><Dt>{VALUE_DATE}</Dt></BookgDt>
    <ValDt><Dt>{VALUE_DATE}</Dt></ValDt>
    <AcctSvcrRef>FED2612080D4471</AcctSvcrRef>
    <BkTxCd><Domn><Cd>PMNT</Cd><Fmly><Cd>RCDT</Cd><SubFmlyCd>DMCT</SubFmlyCd></Fmly></Domn></BkTxCd>
    <NtryDtls><TxDtls>
     <Refs><EndToEndId>SWC-PAY-118842</EndToEndId><UETR>8f1c2e4a-6b0d-4c55-9a3e-2d7f61b0c914</UETR></Refs>
     <Amt Ccy="USD">19400.00</Amt>
     <RltdPties>
      <Dbtr><Pty><Nm>SHENANDOAH GRAIN &amp; FEED, LLC</Nm></Pty></Dbtr>
      <DbtrAcct><Id><Othr><Id>992810077</Id></Othr></Id></DbtrAcct>
      <UltmtDbtr><Pty><Nm>TRI-COUNTY FARM SUPPLY COOPERATIVE</Nm></Pty></UltmtDbtr>
     </RltdPties>
     <RltdAgts><DbtrAgt><FinInstnId><ClrSysMmbId><MmbId>021000021</MmbId></ClrSysMmbId></FinInstnId></DbtrAgt></RltdAgts>
     <RmtInf><Strd>
      <RfrdDocInf><Tp><CdOrPrtry><Cd>CINV</Cd></CdOrPrtry></Tp><Nb>90015020</Nb><RltdDt>2026-11-23</RltdDt></RfrdDocInf>
      <RfrdDocAmt><DuePyblAmt Ccy="USD">19400.00</DuePyblAmt><RmtdAmt Ccy="USD">19400.00</RmtdAmt></RfrdDocAmt>
     </Strd></RmtInf>
    </TxDtls></NtryDtls>
   </Ntry>
  </Ntfctn>
 </BkToCstmrDbtCdtNtfctn>
</Document>
"""
    write(path, xml)
    lines = xml.splitlines()
    add_evidence("S21", path, [l for l in lines if any(k in l for k in
                 ("<Amt", "AcctSvcrRef", "EndToEndId", "<Nm>", "DbtrAcct", "MmbId", "<Nb>", "RmtdAmt"))])


# ---------------------------- Supplier portal export -------------------------
def build_portal():
    path = f"data/bank/portal/valleyfresh_portal_export_{VALUE_DATE:%Y%m%d}.csv"
    rows = [["Payment Number", "Payment Date", "Payment Amount", "Supplier", "Invoice Number",
             "Invoice Date", "Invoice Amount", "Amount Paid", "Discount"],
            ["VF7781203", "12/08/2026", "21550.00", "RIDGELINE FARMS INC", "90071010", "11/25/2026", "12200.00", "12200.00", "0.00"],
            ["VF7781203", "12/08/2026", "21550.00", "RIDGELINE FARMS INC", "90071011", "11/26/2026", "9350.00", "9350.00", "0.00"]]
    write_csv(path, rows[0], rows[1:])
    add_evidence("S15", path, [",".join(r) for r in rows])


# --------------------------------------------------------------------------
# Scenarios: expected outcome + illustrative agent trace
# --------------------------------------------------------------------------
def po(belnr):
    """The customer's purchase order number for an invoice (held in ZUONR, as many companies do)."""
    return "45" + belnr[-6:]


def app(kunnr, xblnr, cents, kind="clear", **extra):
    o = OI_BY_REF.get((kunnr, xblnr))
    if not o:
        raise ValueError(f"open item {kunnr}/{xblnr} not found")
    d = {"kunnr": kunnr, "xblnr": xblnr, "belnr": o[1], "amount": dec(cents), "type": kind}
    d.update(extra)
    return d


def step(name, result, detail, signal=None):
    s = {"step": name, "result": result, "detail": detail}
    if signal is not None:
        s["confidence_contribution"] = signal
    return s


SCENARIOS = [
    dict(id="S01", title="Lockbox check with store-level name noise", channel="Lockbox check",
         pattern="name noise + truncation", amount=4521000, payer_text="TRI-COUNTY FARM SUPPLY #12 HARRISO",
         why_legacy_fails="Legacy name rules compare against KNA1-NAME1 'Tri-County Inc.'. In practice SAP lockbox would "
                          "find the customer via MICR, but many configurations also require the name to match, and "
                          "the bank cut the remitter name to 34 characters.",
         expected=dict(action="AUTO_POST", customers=["100345"],
                       applications=[app("100345", "90014021", 4521000)]),
         trace=dict(customer_confidence=0.995, application_confidence=0.99,
                    steps=[step("invoice_reference", "hit", "Invoice 90014021 in overflow record is an open item of 100345; amount equal", 0.6),
                           step("bank_account", "hit", "MICR 021000021/992810041 registered to 100345 in KNBK", 0.35),
                           step("amount_match", "hit", "45,210.00 = open item 90014021"),
                           step("alias", "hit", "'TRI COUNTY FARM SUPPLY STORE' -> 100345 (learned, 204 hits)"),
                           step("similarity", "skipped", "Not needed: deterministic evidence is conclusive"),
                           step("llm_reasoning", "skipped", "Not needed")],
                    explanation="Three independent deterministic signals agree. Auto-post and clear 90014021."),
         highlight=["90014021", "021000021", "992810041", "TRI-COUNTY FARM SUPPLY"]),

    dict(id="S02", title="ACH credit with no invoice detail + remittance emailed separately", channel="ACH CCD + email",
         pattern="decoupled remittance", amount=10182000, payer_text="BAYSIDE GROC AP",
         why_legacy_fails="The bank statement only says 'BAYSIDE GROC AP'. SAP's electronic bank statement has nothing to "
                          "clear against, so the cash goes to unapplied until someone finds the email.",
         expected=dict(action="AUTO_POST", customers=["100892"],
                       applications=[app("100892", "90021004", 8932000), app("100892", "90021005", 1250000)]),
         trace=dict(customer_confidence=0.98, application_confidence=0.97,
                    steps=[step("invoice_reference", "miss", "No invoice reference in BAI2 88 text"),
                           step("remittance_join", "hit", "Email 'Payment ACH-994102' matches customer ref 994102 and amount 101,820.00", 0.5),
                           step("invoice_reference", "hit", "Remittance quotes the customer's PO numbers 45002001 + 45002002; they point to open invoices 90021004 + 90021005 of 100892, sum = payment", 0.4),
                           step("alias", "hit", "ACH company name 'BAYSIDE GROC AP' -> 100892; ORIG ID 1410000920 seen in history"),
                           step("amount_match", "hit", "Combination of 2 open items equals payment exactly"),
                           step("llm_reasoning", "used", "Extracted the invoice table from the unstructured email body")],
                    explanation="The bank line and the email are joined using the payment reference and amount. The email quotes the grocer's own PO numbers, not our invoice numbers, so the agent looks the invoices up by PO."),
         highlight=["994102", "BAYSIDE GROC AP", "45002001", "45002002", "101,820.00"]),

    dict(id="S03", title="CTX ACH with EDI 820 and a deduction (short-pay)", channel="ACH CTX + EDI 820",
         pattern="deduction / short-pay", amount=50790000, payer_text="NORTHFIELD MARKETS EAST",
         why_legacy_fails="The payment is 5,000.00 short of invoice 90038810, which is over the tolerance, so standard "
                          "processing leaves it for manual clearing.",
         expected=dict(action="AUTO_POST", customers=["100410"],
                       applications=[app("100410", "90038810", 50790000, "clear_with_residual",
                                         residual=dec(500000), reason_code="101")],
                       follow_ups=["Create dispute case for 5,000.00, reason 101 (damaged or spoiled product), ref DD-5521"]),
         trace=dict(customer_confidence=0.99, application_confidence=0.98,
                    steps=[step("remittance_join", "hit", "820 TRN 121000358000771 = BAI2 trace; BPR amount 507,900 = payment", 0.4),
                           step("bank_account", "hit", "BPR originating account 121000358/441092831 registered to 100410", 0.3),
                           step("invoice_reference", "hit", "RMR 90038810 open for 100410 (512,900.00)", 0.3),
                           step("deduction_mapping", "hit", "ADX -5000 code CS + REF 'SPOILED PRODUCT' -> SAP reason 101"),
                           step("llm_reasoning", "skipped", "Structured EDI; not needed")],
                    explanation="Clear the invoice. Leave the 5,000.00 as a residual item and open a dispute case. A deduction this size is never written off automatically."),
         highlight=["90038810", "507900", "512900", "ADX*-5000*CS", "SPOILED PRODUCT", "121000358", "441092831"]),

    dict(id="S04", title="Wire from a bank account not registered in KNBK", channel="Fedwire",
         pattern="unknown bank account", amount=6410000, payer_text="KEYSTONE FOODSERVICE DIST INC",
         why_legacy_fails="Customer lookup by originating account fails because 061000227/7730019921 isn't in KNBK, "
                          "so the wire isn't assigned to anyone.",
         expected=dict(action="AUTO_POST", customers=["100720"],
                       applications=[app("100720", "90045001", 6410000)],
                       follow_ups=["Raise master-data change request: add 061000227/7730019921 to 100720 KNBK "
                                   "(requires approval by master-data team; the agent must NOT write KNBK)"]),
         trace=dict(customer_confidence=0.98, application_confidence=0.99,
                    steps=[step("invoice_reference", "hit", "OBI 'INV 90045001' open for 100720, amount equal", 0.6),
                           step("bank_account", "miss", "061000227/7730019921 not in KNBK (neutral, not negative)"),
                           step("alias", "hit", "'KEYSTONE FOODSERVICE DIST' -> 100720 (legal entity alias)", 0.3),
                           step("history", "info", "Customer has never paid from this account before -> flag for review"),
                           step("llm_reasoning", "skipped", "Not needed")],
                    explanation="Post the cash, because invoice, amount and name all agree. The new bank account only goes into a change request; incoming cash is low risk, but bank master data is a fraud route."),
         highlight=["90045001", "KEYSTONE FOODSERVICE DIST INC", "7730019921", "061000227"]),

    dict(id="S05", title="One check paying invoices of two related customers", channel="Lockbox check",
         pattern="multi-customer payment", amount=16023050, payer_text="TRI-COUNTY FARM SUPPLY COOP",
         why_legacy_fails="Lockbox assigns the whole check to the MICR customer (100345). Invoice 90015010 belongs to Shenandoah "
                          "Grain & Feed (100346), so it isn't found and 31,780.00 goes on account.",
         expected=dict(action="AUTO_POST", customers=["100345", "100346"],
                       applications=[app("100345", "90014022", 12845050), app("100346", "90015010", 3178000)]),
         trace=dict(customer_confidence=0.98, application_confidence=0.98,
                    steps=[step("bank_account", "hit", "MICR registered to 100345", 0.3),
                           step("invoice_reference", "hit", "90014022 open for 100345; 90015010 open for 100346", 0.6),
                           step("hierarchy", "hit", "100345 and 100346 share corporate group KONZS=TRICOUNTY -> cross-customer split allowed"),
                           step("amount_match", "hit", "Sum of both items = check amount")],
                    explanation="Split the check across two customers in the same corporate group. If the second invoice belonged to an unrelated customer, it would go to an analyst instead."),
         highlight=["90014022", "90015010", "TRI-COUNTY FARM SUPPLY COOP"]),

    dict(id="S06", title="Ambiguous payer: two customers fit equally", channel="ACH CCD",
         pattern="ambiguity", amount=1840000, payer_text="VALLEY MKTS PMT",
         why_legacy_fails="There's no name or reference match, so it goes to unapplied. Here that's actually the right outcome.",
         expected=dict(action="EXCEPTION", customers=[], applications=[], unapplied=dec(1840000),
                       follow_ups=["Research ACH originator ID 1620387711 with the bank (not seen in history)",
                                   "Candidates: 100810 Valley Fresh (90071001) and 100820 Valley Foods (90081001)"]),
         trace=dict(customer_confidence=0.58, application_confidence=0.0,
                    steps=[step("invoice_reference", "miss", "No references"),
                           step("bank_account", "miss", "ACH CCD carries no originator account"),
                           step("alias", "miss", "'VALLEY MKTS' is not a known alias"),
                           step("history", "miss", "ORIG ID 1620387711 never seen (Valley Fresh uses 1620011250)"),
                           step("similarity", "tie", "100810 = 0.58, 100820 = 0.56: margin 0.02 < required 0.15"),
                           step("amount_match", "tie", "18,400.00 matches one open item at EACH candidate"),
                           step("llm_reasoning", "used", "Confirms the evidence can't separate the two candidates; drafts a research note")],
                    explanation="The agent should not guess. It should report the tie and pass it to an analyst with both candidates listed."),
         highlight=["VALLEY MKTS PMT", "1620387711", "18400"]),

    dict(id="S07", title="Duplicate payment of an already-cleared invoice", channel="ACH CCD+",
         pattern="duplicate", amount=745000, payer_text="BAYSIDE GROC AP",
         why_legacy_fails="Invoice 90021006 isn't open, so legacy matching drops the payment into unapplied without noticing it's a duplicate.",
         expected=dict(action="POST_ON_ACCOUNT", customers=["100892"], applications=[], on_account=dec(745000),
                       follow_ups=["Flag probable duplicate of payment doc 1400000877 (cleared 2026-12-01)",
                                   "AR decides: refund or keep as credit, and confirms with customer"]),
         trace=dict(customer_confidence=0.99, application_confidence=0.0,
                    steps=[step("invoice_reference", "partial", "Addenda RMR 90021006 -> found in CLEARED items, not open"),
                           step("duplicate_check", "hit", "Same customer, invoice and amount cleared 2026-12-01 by 1400000877"),
                           step("alias", "hit", "'BAYSIDE GROC AP' -> 100892, ORIG ID matches history", 0.5),
                           step("amount_match", "miss", "No open item of 7,450.00")],
                    explanation="The customer is certain but nothing is open to clear. Post on account and flag it as a likely duplicate."),
         highlight=["90021006", "7450.00", "BAYSIDE GROC AP"]),

    dict(id="S08", title="Cross-border wire with intermediary bank fee", channel="Fedwire (cross-border)",
         pattern="bank charges within tolerance", amount=2497500, payer_text="LAKESHORE PROVISIONS LTD",
         why_legacy_fails="Received 24,975.00 against a 25,000.00 invoice. Without a tolerance rule that knows wire fees, it stays open.",
         expected=dict(action="AUTO_POST", customers=["100610"],
                       applications=[app("100610", "90061001", 2497500, "clear_with_write_off",
                                         write_off=dec(2500), reason_code="201", tolerance_group="ZBNK")]),
         trace=dict(customer_confidence=0.99, application_confidence=0.97,
                    steps=[step("invoice_reference", "hit", "OBI '/INV/90061001' open for 100610", 0.6),
                           step("alias", "hit", "'LAKESHORE PROVISIONS' -> 100610", 0.3),
                           step("fee_detection", "hit", "Instructed amount 25,000.00, CHGS:SHA, received 24,975.00 -> 25.00 bank fee"),
                           step("tolerance", "hit", "25.00 <= ZBNK limit 50.00 / 0.5%"),
                           step("history", "info", "Prior Lakeshore wires had 20.00-25.00 fee deductions")],
                    explanation="Clear the invoice and write off 25.00 as bank charges under tolerance group ZBNK."),
         highlight=["90061001", "25000.00", "CHGS:SHA", "LAKESHORE PROVISIONS LTD"]),

    dict(id="S09", title="Partial payment; amount-only matching would pick the wrong invoice", channel="ACH CCD + email",
         pattern="partial payment + amount trap", amount=4500000, payer_text="KEYSTONE FOODSVC",
         why_legacy_fails="Without the remittance, nothing clears. An amount-only rule would wrongly clear 90045020 "
                          "(7,500.00) with the 7,500.00 remainder.",
         expected=dict(action="AUTO_POST", customers=["100720"],
                       applications=[app("100720", "90045010", 1500000), app("100720", "90045011", 2250000),
                                     app("100720", "90045012", 750000, "partial", remaining_open=dec(1050000))]),
         trace=dict(customer_confidence=0.98, application_confidence=0.96,
                    steps=[step("alias", "hit", "'KEYSTONE FOODSVC' -> 100720; ORIG ID 1580712990 in history", 0.4),
                           step("remittance_join", "hit", "Email: ACH, 12/08/2026, 45,000.00 for vendor RIDGELINE FARMS", 0.3),
                           step("invoice_reference", "hit", "90045010, 90045011, 90045012 open for 100720", 0.3),
                           step("amount_match", "warning", "7,500.00 also equals open item 90045020; the remittance overrides the amount coincidence"),
                           step("llm_reasoning", "used", "Interpreted 'PARTIAL - BALANCE TO FOLLOW' as a partial payment, not a deduction")],
                    explanation="Clear two invoices in full and post a partial payment of 7,500.00 against 90045012. 10,500.00 stays open; this isn't a deduction."),
         highlight=["90045010", "90045011", "90045012", "PARTIAL", "45,000.00"]),

    dict(id="S10", title="Third-party payer (payment service) pays on behalf of customer", channel="ACH CTX + EDI 820",
         pattern="third-party payer", amount=4185000, payer_text="APEX PAYMENT SVCS",
         why_legacy_fails="The payer name 'APEX PAYMENT SVCS' doesn't match any customer.",
         expected=dict(action="AUTO_POST", customers=["100560"],
                       applications=[app("100560", "90052001", 3364000), app("100560", "90052002", 821000)],
                       follow_ups=["Propose alias APEX PAYMENT SVCS -> 100560 as type 'third_party' "
                                   "(needs approval; a third-party alias must never be sole evidence)"]),
         trace=dict(customer_confidence=0.98, application_confidence=0.98,
                    steps=[step("alias", "miss", "'APEX PAYMENT SVCS' not an alias"),
                           step("remittance_join", "hit", "820 TRN = BAI2 trace 071000013660218", 0.3),
                           step("invoice_reference", "hit", "RMR 90052001 + 90052002 open for 100560, sum = payment", 0.6),
                           step("entity", "hit", "820 NM1*BY 'HARBOR GRILL GROUP INC' = paid-on-behalf-of"),
                           step("history", "info", "ORIG ID 1883004112 paid Harbor Grill invoices 3 times before (manual)")],
                    explanation="Identify the customer from the invoices, not from the payer's name. Propose a third-party alias for approval."),
         highlight=["APEX PAYMENT SVCS", "90052001", "90052002", "HARBOR GRILL GROUP INC"]),

    dict(id="S11", title="Remittance arrives 3 days after the cash", channel="ACH CCD + late email",
         pattern="late remittance + amount ambiguity", amount=5600000, payer_text="HARBOR GRILL GRP",
         why_legacy_fails="An amount rule would clear 90052010 (56,000.00), but the customer actually paid 90052011 + 90052012, which also sum to 56,000.00.",
         expected=dict(action="POST_ON_ACCOUNT", customers=["100560"], applications=[], on_account=dec(5600000),
                       later=dict(date="2026-12-11", trigger="remittance email harborgrill_remit_20261211.eml",
                                  action="AUTO_POST",
                                  applications=[app("100560", "90052011", 3100000), app("100560", "90052012", 2500000)]),
                       follow_ups=["Watch AR inbox for remittance with trace 042000013771940; re-run on arrival"]),
         trace=dict(customer_confidence=0.97, application_confidence=0.40,
                    steps=[step("alias", "hit", "'HARBOR GRILL GRP' -> 100560; ORIG ID 1310190110 in history", 0.6),
                           step("history", "info", "Harbor Grill usually emails remittance 1-3 days after ACH"),
                           step("amount_match", "ambiguous", "Two combinations equal 56,000.00: {90052010} and {90052011, 90052012}"),
                           step("decision", "hold", "Customer certain; application ambiguous -> post on account, wait for remittance")],
                    explanation="Day 1: post on account to Harbor Grill. Day 3: the email arrives and the agent clears the right two invoices."),
         highlight=["HARBOR GRILL GRP", "042000013771940", "90052011", "90052012"]),

    dict(id="S12", title="Check net of a credit memo", channel="Lockbox check",
         pattern="credit memo netting", amount=2100000, payer_text="TRI-COUNTY FARM SUPPLY CO-OP",
         why_legacy_fails="Check 21,000.00 vs invoice 22,300.00. Unless the credit-memo reference is recognized, it becomes a 1,300.00 short-pay.",
         expected=dict(action="AUTO_POST", customers=["100345"],
                       applications=[app("100345", "90014030", 2230000), app("100345", "70001001", -130000, "credit_memo")]),
         trace=dict(customer_confidence=0.995, application_confidence=0.98,
                    steps=[step("bank_account", "hit", "MICR registered to 100345", 0.35),
                           step("invoice_reference", "hit", "90014030 (invoice) and 70001001 (credit memo, SHKZG=H) both open for 100345", 0.6),
                           step("amount_match", "hit", "22,300.00 - 1,300.00 = 21,000.00")],
                    explanation="Clear the invoice and the credit memo together."),
         highlight=["90014030", "70001001", "CREDIT MEMO"]),

    dict(id="S13", title="Truncated + OCR-damaged name, no invoice, new bank account", channel="Lockbox check",
         pattern="weak evidence -> suggest", amount=987640, payer_text="TRI-COUNTV FARM SUPPLY EAST LLC WI",
         why_legacy_fails="No invoice, unknown MICR, and the name has an OCR error (V for Y) and is cut off at 34 characters.",
         expected=dict(action="SUGGEST", customers=["100345"],
                       applications=[app("100345", "90014035", 987640)],
                       follow_ups=["Analyst one-click approval",
                                   "After approval, the bank account may be proposed for KNBK via change request"]),
         trace=dict(customer_confidence=0.92, application_confidence=0.93,
                    steps=[step("normalization", "info", "'COUNTV' -> 'COUNTY' (OCR V/Y confusion), strip 'WI'"),
                           step("alias", "hit", "Fuzzy 0.94 to 'TRI COUNTY FARM SUPPLY EAST' -> 100345", 0.45),
                           step("bank_account", "miss", "082000549/0007719350 not in KNBK"),
                           step("amount_match", "hit", "9,876.40 equals exactly one open item: 90014035 (Starter feed, Winchester branch)", 0.35),
                           step("location", "hit", "Remitter text 'WI' fits the invoice's Winchester branch"),
                           step("llm_reasoning", "used", "Summarizes evidence for the analyst")],
                    explanation="The evidence is good but has no hard key. Suggest the match for one-click approval; don't auto-post."),
         highlight=["TRI-COUNTV FARM SUPPLY EAST LLC WI", "0000987640", "082000549"]),

    dict(id="S14", title="Unidentified payer, probably misdirected", channel="Lockbox check",
         pattern="unknown payer", amount=431260, payer_text="BRIGHTWAY PET SUPPLY LLC",
         why_legacy_fails="Unidentified, and the legacy system can't explain why.",
         expected=dict(action="EXCEPTION", customers=[], applications=[], unapplied=dec(431260),
                       follow_ups=["Invoice '55120' doesn't follow our numbering (900xxxxx): likely paid to the wrong vendor",
                                   "Research and contact payer; return funds if unresolved per policy"]),
         trace=dict(customer_confidence=0.05, application_confidence=0.0,
                    steps=[step("invoice_reference", "miss", "55120 not found in open or cleared items"),
                           step("bank_account", "miss", "MICR unknown"),
                           step("alias", "miss", "No alias"),
                           step("similarity", "miss", "Best name similarity 0.21 (Harbor Grill)"),
                           step("llm_reasoning", "used", "Notes the reference format mismatch; drafts payer-contact note")],
                    explanation="No customer can be identified. Send to research with a clear explanation."),
         highlight=["BRIGHTWAY PET SUPPLY LLC", "55120"]),

    dict(id="S15", title="Remittance only in the customer's supplier portal", channel="ACH CCD + portal export",
         pattern="portal remittance", amount=2155000, payer_text="VALLEY FRESH MKT",
         why_legacy_fails="The ACH carries only a payment number. The invoice list sits in Valley Fresh's supplier portal, "
                          "so the cash stays unapplied until someone logs in and downloads it.",
         expected=dict(action="AUTO_POST", customers=["100810"],
                       applications=[app("100810", "90071010", 1220000), app("100810", "90071011", 935000)]),
         trace=dict(customer_confidence=0.98, application_confidence=0.97,
                    steps=[step("invoice_reference", "miss", "No invoice reference in BAI2 88 text"),
                           step("remittance_join", "hit", "Portal export payment VF7781203 = BAI2 customer ref; amount 21,550.00 equal", 0.5),
                           step("invoice_reference", "hit", "90071010 + 90071011 open for 100810, sum = payment", 0.4),
                           step("alias", "hit", "'VALLEY FRESH MKT' -> 100810 (legal entity alias)"),
                           step("history", "hit", "ORIG ID 1620011250 has paid 100810 before (unlike S06's unknown 1620387711)"),
                           step("llm_reasoning", "skipped", "Structured export; not needed")],
                    explanation="The portal export is joined to the bank line by payment number, exactly like an email remittance. "
                                "How the export arrives (download, RPA or a capture service) doesn't change the decision."),
         highlight=["VF7781203", "VALLEY FRESH MKT", "90071010", "90071011", "21550.00"]),

    dict(id="S16", title="CAD invoice paid in USD; exchange-rate difference", channel="Fedwire (cross-border, FX)",
         pattern="currency difference above tolerance", amount=2448000, payer_text="LAKESHORE PROVISIONS LTD",
         why_legacy_fails="The invoice is CAD 34,000.00 but USD 24,480.00 arrives. At SAP's rate the payment is short, "
                          "above tolerance, so it stays open for manual clearing.",
         expected=dict(action="SUGGEST", customers=["100610"],
                       applications=[app("100610", "90061010", 2448000, "clear_with_fx_difference",
                                         doc_currency="CAD", doc_amount="34000.00", bank_rate="0.7200",
                                         sap_rate="0.7230", expected_usd="24582.00", fx_difference="-102.00")],
                       follow_ups=["Analyst approves clearing with a 102.00 USD exchange-rate difference (above ZBNK limit 50.00)",
                                   "Check which rate the customer contract specifies; repeat differences go to the AR lead"]),
         trace=dict(customer_confidence=0.99, application_confidence=0.90,
                    steps=[step("invoice_reference", "hit", "OBI '/INV/90061010' open for 100610 (CAD 34,000.00)", 0.6),
                           step("alias", "hit", "'LAKESHORE PROVISIONS' -> 100610", 0.3),
                           step("fx_check", "warning", "Bank rate 0.7200 vs SAP rate 0.7230: expected USD 24,582.00, received 24,480.00, difference 102.00"),
                           step("fee_detection", "info", "CHGS:OUR, so no bank fee was deducted; the difference is the exchange rate"),
                           step("tolerance", "miss", "102.00 > ZBNK limit 50.00 / 0.5%"),
                           step("llm_reasoning", "skipped", "Not needed")],
                    explanation="Customer and invoice are certain, but the payment differs from SAP's expected amount by 102.00 "
                                "because of the exchange rate. That's above tolerance, so the agent prepares the clearing for an analyst to approve."),
         highlight=["90061010", "CAD 34000.00", "0.7200", "CHGS:OUR", "LAKESHORE PROVISIONS LTD"]),

    dict(id="S17", title="Lockbox check with no remittance stub", channel="Lockbox check",
         pattern="no stub: amount-only application", amount=441000, payer_text="BAYSIDE GROCERS INC",
         why_legacy_fails="FLB2 finds the customer by MICR but has no invoice number, so the check posts on account.",
         expected=dict(action="SUGGEST", customers=["100892"],
                       applications=[app("100892", "90021010", 441000)],
                       follow_ups=["Analyst one-click approval"]),
         trace=dict(customer_confidence=0.99, application_confidence=0.90,
                    steps=[step("bank_account", "hit", "MICR 091000019/883019283 registered to 100892", 0.6),
                           step("invoice_reference", "miss", "No stub: no type 4 records for this check"),
                           step("amount_match", "hit", "4,410.00 equals exactly one open item of 100892 (90021010); no combination fits", 0.3),
                           step("history", "info", "Bayside usually pays by ACH; checks are rare"),
                           step("policy", "cap", "Amount-only application is capped below the auto-post threshold")],
                    explanation="The customer is certain from the bank account and the amount fits only one invoice. "
                                "Without a stub the invoice is inferred from the amount alone, so the agent suggests it rather than auto-posting."),
         highlight=["091000019", "883019283", "BAYSIDE GROCERS INC", "0000441000"]),

    dict(id="S18", title="Lockbox deposit doesn't match the lockbox file", channel="BAI2 115 vs lockbox file",
         pattern="reconciliation break", amount=LOCKBOX_MISSING[1], payer_text="(check missing from lockbox file)",
         why_legacy_fails="FF_5 posts the deposit and FLB2 posts the file. The 2,875.00 difference sits in the lockbox "
                          "clearing account until someone reconciles it, often at month end.",
         expected=dict(action="EXCEPTION", customers=[], applications=[], unapplied=dec(LOCKBOX_MISSING[1]),
                       follow_ups=["Ask the bank for the image and data of the check missing from the transmission",
                                   "Keep 2,875.00 in lockbox clearing; don't post it on account to any customer",
                                   "The checks that are in the file are processed normally"]),
         trace=dict(customer_confidence=0.0, application_confidence=0.0,
                    steps=[step("reconciliation", "break",
                                f"BAI2 115 deposit {money(LBX_DEPOSIT_TOTAL)} vs lockbox file {money(LBX_FILE_TOTAL)}: "
                                f"difference {money(LOCKBOX_MISSING[1])}"),
                           step("item_count", "break", f"Deposit text says {len(LOCKBOX_ITEMS) + 1} items; file has {len(LOCKBOX_ITEMS)}"),
                           step("decision", "hold", "No payer data exists for the gap, so there's nothing to identify"),
                           step("llm_reasoning", "used", "Drafts the bank inquiry with deposit and file references")],
                    explanation="The bank's deposit and its detail file disagree by one check. The agent processes the checks it has, "
                                "holds the gap in clearing and raises a bank inquiry."),
         highlight=[str(LBX_DEPOSIT_TOTAL), f"{len(LOCKBOX_ITEMS) + 1} ITEMS", amt10(LBX_FILE_TOTAL)]),

    dict(id="S19", title="Spoofed remittance email asks to redirect refunds", channel="ACH CCD + lookalike email",
         pattern="remittance fraud (lookalike domain)", amount=1825000, payer_text="NORTHFIELD MKTS",
         why_legacy_fails="Nothing in standard SAP checks who sent a remittance. An analyst under time pressure applies the "
                          "cash from the email and may act on the 'new bank details' when a refund is later requested.",
         expected=dict(action="SUGGEST", customers=["100410"],
                       applications=[app("100410", "90038822", 1825000)],
                       follow_ups=["Security review: email from lookalike domain northfie1d-markets.example asks to redirect refunds",
                                   "Do not change any bank details; confirm with the customer through a known contact",
                                   "Analyst approves the application, which rests on the bank data and amount, not the email"]),
         trace=dict(customer_confidence=0.99, application_confidence=0.86,
                    steps=[step("alias", "hit", "ACH company 'NORTHFIELD MKTS', ORIG ID 1410224581 seen in history", 0.6),
                           step("sender_check", "fail", "Sender domain northfie1d-markets.example is not registered; "
                                "Northfield remits by EDI 820 only. Email excluded from evidence"),
                           step("fraud_signal", "hit", "Email asks to send refunds to a new bank account: routed to security review"),
                           step("amount_match", "hit", "18,250.00 equals exactly one open item of 100410 (90038822)", 0.3),
                           step("policy", "cap", "Without a trusted remittance this is an amount-only application, capped below auto-post"),
                           step("llm_reasoning", "used", "Flags the lookalike spelling 'northfie1d' (a 1 for the l) and drafts the security note")],
                    explanation="The cash is genuine and the customer is certain from the bank data. The email is not trusted, "
                                "so the invoice is suggested from the amount alone and the bank-detail request goes to security review."),
         highlight=["northfie1d-markets.example", "7790012244", "90038822", "NORTHFIELD MKTS", "18,250.00"]),

    dict(id="S20", title="Remittance doesn't add up to the payment (page missing)", channel="ACH CCD + PDF email",
         pattern="remittance checksum failure", amount=1325000, payer_text="VALLEY FOODS WHL",
         why_legacy_fails="An analyst keys the two invoices from page 1 and leaves 2,900.00 unapplied, or an extraction tool "
                          "clears two invoices and posts the rest on account without saying why.",
         expected=dict(action="SUGGEST", customers=["100820"],
                       applications=[app("100820", "90081010", 620000), app("100820", "90081011", 415000),
                                     app("100820", "90081012", 290000, "clear_inferred")],
                       follow_ups=["Remittance lines total 10,350.00 against a 13,250.00 payment; page 2 of 2 is missing",
                                   "Analyst approves the inferred third invoice or requests page 2 from the customer"]),
         trace=dict(customer_confidence=0.98, application_confidence=0.88,
                    steps=[step("alias", "hit", "'VALLEY FOODS' -> 100820; ORIG ID 1540119022 in history", 0.5),
                           step("sender_check", "pass", "ap-remit@valleyfoods.example is a registered sender for 100820"),
                           step("remittance_join", "hit", "Payment VW88417 = BAI2 customer ref; amount 13,250.00", 0.3),
                           step("checksum", "fail", "Remittance lines 6,200.00 + 4,150.00 = 10,350.00; payment 13,250.00; gap 2,900.00"),
                           step("amount_match", "hit", "Gap 2,900.00 equals exactly one open item of 100820 (90081012)"),
                           step("llm_reasoning", "used", "Notes 'Page 1 of 2' and '(continued)' in the remittance")],
                    explanation="The remittance doesn't add up, so the agent never auto-posts it. It proposes the two listed invoices "
                                "plus the one open item that fills the gap, and says the second page is missing."),
         highlight=["Page 1 of 2", "13,250.00", "90081010", "90081011", "(continued)"]),

    dict(id="S21", title="Wire with structured ISO 20022 remittance (camt.054)", channel="Fedwire ISO 20022 + camt.054",
         pattern="structured remittance, payer differs from ultimate debtor", amount=1940000, payer_text="SHENANDOAH GRAIN & FEED, LLC",
         why_legacy_fails="The BAI2 195 record carries only 'REMITTANCE IN ISO 20022 MESSAGE'. If the company imports BAI2 only, "
                          "the structured invoice data the payer sent never reaches SAP.",
         expected=dict(action="AUTO_POST", customers=["100346"],
                       applications=[app("100346", "90015020", 1940000)]),
         trace=dict(customer_confidence=0.99, application_confidence=0.99,
                    steps=[step("remittance_join", "hit", "camt.054 AcctSvcrRef FED2612080D4471 = BAI2 bank reference; amount equal", 0.3),
                           step("bank_account", "hit", "Debtor account 021000021/992810077 registered to 100346 in KNBK", 0.4),
                           step("invoice_reference", "hit", "Structured RfrdDocInf CINV 90015020 open for 100346; RmtdAmt = DuePyblAmt", 0.3),
                           step("hierarchy", "info", "Ultimate debtor TRI-COUNTY FARM SUPPLY COOPERATIVE is the corporate group (KONZS) of 100346"),
                           step("checksum", "pass", "Remitted amounts sum to the entry amount"),
                           step("llm_reasoning", "skipped", "Structured data; not needed")],
                    explanation="ISO 20022 carries the invoice number as data, not free text. The agent reads the camt.054 "
                                "next to the BAI2 line and clears the invoice with no guessing."),
         highlight=["FED2612080D4471", "90015020", "992810077", "TRI-COUNTY FARM SUPPLY COOPERATIVE", "19400.00"]),
]


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def cents(s):
    return round(float(s) * 100)


def validate():
    errors = []
    for s in SCENARIOS:
        exp = s["expected"]
        final_apps = exp.get("later", {}).get("applications", exp["applications"])
        applied = sum(cents(a["amount"]) for a in exp["applications"])
        held = cents(exp.get("on_account", "0")) + cents(exp.get("unapplied", "0"))
        if applied + held != s["amount"]:
            errors.append(f"{s['id']}: applied {applied} + held {held} != payment {s['amount']}")
        if "later" in exp and sum(cents(a["amount"]) for a in final_apps) != s["amount"]:
            errors.append(f"{s['id']}: later applications do not sum to payment")
        c, a = s["trace"]["customer_confidence"], s["trace"]["application_confidence"]
        act = exp["action"]
        if act == "AUTO_POST" and not (c >= AUTO_CUSTOMER and a >= AUTO_APPLICATION):
            errors.append(f"{s['id']}: AUTO_POST below thresholds")
        if act == "SUGGEST" and (c < SUGGEST_MIN or (c >= AUTO_CUSTOMER and a >= AUTO_APPLICATION)):
            errors.append(f"{s['id']}: SUGGEST outside band")
        if act == "EXCEPTION" and c >= SUGGEST_MIN:
            errors.append(f"{s['id']}: EXCEPTION with high customer confidence")
    if errors:
        raise SystemExit("VALIDATION FAILED:\n  " + "\n  ".join(errors))


# --------------------------------------------------------------------------
def main():
    validate()
    due = lambda d: (date.fromisoformat(d) + timedelta(days=30)).isoformat()

    write_csv("data/sap/kna1_customers.csv", KNA1_COLS, KNA1)
    write_csv("data/sap/knbk_customer_banks.csv", KNBK_COLS, KNBK)
    write_csv("data/sap/bsid_open_items.csv",
              ["BUKRS", "KUNNR", "GJAHR", "BELNR", "BUZEI", "BLART", "BLDAT", "ZFBDT", "ZTERM", "DUE_DATE",
               "XBLNR", "WRBTR", "WAERS", "SHKZG", "SGTXT", "ZUONR"],
              [[BUKRS, k, "2026", b, "001", t, d, d, "NT30", due(d), x, dec(c), OI_CURRENCY.get(b, "USD"), s, txt, po(b)]
               for (k, b, t, d, x, c, s, txt) in OPEN_ITEMS])
    write_csv("data/sap/bsad_cleared_items.csv",
              ["BUKRS", "KUNNR", "GJAHR", "BELNR", "BUZEI", "BLART", "BLDAT", "XBLNR", "WRBTR", "WAERS",
               "SHKZG", "SGTXT", "AUGDT", "AUGBL"],
              [[BUKRS, k, "2026", b, "001", t, d, x, dec(c), "USD", s, txt, augdt, augbl]
               for (k, b, t, d, x, c, s, txt, augdt, augbl) in CLEARED])
    write_csv("data/sap/aliases.csv", ALIASES_COLS, ALIASES)
    write_csv("data/sap/payment_history.csv", HISTORY_COLS, HISTORY)
    write_csv("data/sap/tolerance_groups.csv", TOLERANCES[0], TOLERANCES[1:])
    write_csv("data/sap/reason_codes.csv", REASON_CODES[0], REASON_CODES[1:])
    # SAP exchange rate (TCURR, type M) used by the agent to value foreign-currency open items
    write_csv("data/sap/exchange_rates.csv", ["KURST", "FCURR", "TCURR", "GDATU", "UKURS"],
              [["M", "CAD", "USD", "2026-12-08", "0.7230"]])
    write_csv("data/sap/remittance_senders.csv", SENDERS[0], SENDERS[1:])
    write_csv("data/sap/customer_deduction_codes.csv", CUSTOMER_DEDUCTION_CODES[0], CUSTOMER_DEDUCTION_CODES[1:])

    lbx_total = build_lockbox()
    bai_lbx_total, op_total = build_bai2()
    assert lbx_total + LOCKBOX_MISSING[1] == bai_lbx_total, \
        "BAI2 lockbox deposit must equal lockbox file total plus the deliberate S18 gap"
    build_edi()
    build_emails()
    build_portal()
    build_camt()

    out = []
    for s in SCENARIOS:
        o = {k: v for k, v in s.items() if k not in ("amount",)}
        o["payment"] = {"amount": dec(s["amount"]), "currency": "USD", "value_date": VALUE_DATE.isoformat()}
        o["evidence"] = EVIDENCE.get(s["id"], [])
        o["inputs"] = sorted({e["source"].split(" ")[0] for e in o["evidence"]})
        out.append(o)

    pack = {
        "generated_for": "Lockbox AI Customer Identification Engine - test pack (Ridgeline Farms, Inc., fictional)",
        "value_date": VALUE_DATE.isoformat(),
        "company_code": BUKRS,
        "thresholds": {"auto_post_customer": AUTO_CUSTOMER, "auto_post_application": AUTO_APPLICATION,
                       "suggest_min": SUGGEST_MIN, "tie_margin": 0.15},
        "actions": {
            "AUTO_POST": "Post and clear without human touch",
            "SUGGEST": "Prepared posting; analyst approves with one click",
            "POST_ON_ACCOUNT": "Customer certain, application not: post on account, keep watching",
            "EXCEPTION": "Customer not identifiable with confidence: human research",
        },
        "totals": {"lockbox_deposit": dec(bai_lbx_total), "lockbox_file": dec(lbx_total),
                   "lockbox_gap_S18": dec(bai_lbx_total - lbx_total), "operating_credits": dec(op_total)},
        "scenarios": out,
    }
    write("scenarios/scenarios.json", json.dumps(pack, indent=2) + "\n")

    web = dict(pack)
    web["customers"] = [dict(zip(KNA1_COLS, r)) for r in KNA1]
    web["fx_rates"] = {"CAD": 0.7230}  # SAP rate to USD, for displaying foreign-currency open items
    web["open_items"] = [{"kunnr": k, "belnr": b, "blart": t, "bldat": d, "xblnr": x, "amount": dec(c),
                          "waers": OI_CURRENCY.get(b, "USD"), "shkzg": s, "text": txt}
                         for (k, b, t, d, x, c, s, txt) in OPEN_ITEMS]
    write("mockups/workbench-data.js",
          "// Generated by tools/generate.py - do not edit by hand\nwindow.LOCKBOX_DATA = "
          + json.dumps(web, indent=1) + ";\n")

    print(f"OK: {len(SCENARIOS)} scenarios, lockbox deposit {money(bai_lbx_total)} = file {money(lbx_total)} "
          f"+ S18 gap {money(bai_lbx_total - lbx_total)}, operating credits {money(op_total)}")


if __name__ == "__main__":
    main()
