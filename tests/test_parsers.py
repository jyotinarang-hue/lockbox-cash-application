"""Bank file and remittance parsers: BAI2, BAI lockbox, camt.054, EDI 820, email and portal export."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from agent.sources import (Inbox, cents, parse_bai2, parse_camt054, parse_edi820, parse_email, parse_lockbox,
                           parse_portal)

from .conftest import BANK


def one(folder, pattern):
    return next((BANK / folder).glob(pattern))


def test_cents_handles_sign_and_blank():
    assert cents("0000012345") == Decimal("123.45")
    assert cents("-500") == Decimal("-5")
    assert cents("") == Decimal(0)


# ----------------------------------------------------------------- BAI2

def test_bai2_lockbox_deposit_and_operating_credits():
    receipts, lockbox_deposit = parse_bai2(one("bai2", "*.bai2"))
    assert lockbox_deposit == Decimal("247914.50")          # type 115, kept apart from item-level receipts
    assert len(receipts) == 14
    assert {r.channel for r in receipts} == {"ACH", "WIRE"}
    assert all(r.value_date == date(2026, 12, 8) for r in receipts)


def test_bai2_ach_originator_and_trace_from_88_continuations():
    receipts, _ = parse_bai2(one("bai2", "*.bai2"))
    bayside = next(r for r in receipts if r.ref == "FLB26120800201")
    assert bayside.amount == Decimal("101820.00")
    assert bayside.payer_text == "BAYSIDE GROC AP"
    assert bayside.ach_id == "1410000920"
    assert bayside.trace == "091000019944102"


def test_bai2_wire_instructed_amount_rate_and_charges():
    receipts, _ = parse_bai2(one("bai2", "*.bai2"))
    wires = {r.amount: r for r in receipts if r.channel == "WIRE"}
    fee = wires[Decimal("24975")]
    assert fee.instructed == {"ccy": "USD", "amount": Decimal("25000.00"), "charges": "SHA"}
    fx = wires[Decimal("24480")]
    assert fx.instructed["ccy"] == "CAD" and fx.instructed["rate"] == Decimal("0.7200")
    new_account = wires[Decimal("64100")]
    assert (new_account.routing, new_account.account) == ("061000227", "7730019921")


# ------------------------------------------------------------ BAI lockbox

def test_lockbox_fixed_width_checks_and_stub_invoices():
    receipts, file_total, deposit_date = parse_lockbox(one("lockbox", "*.lbx"))
    assert len(receipts) == 6
    assert file_total == Decimal("245039.50")
    assert deposit_date == date(2026, 12, 8)
    first = receipts[0]
    assert first.ref == "LBX-001-001"
    assert first.amount == Decimal("45210.00")
    assert (first.routing, first.account) == ("021000021", "992810041")
    assert first.payer_text == "TRI-COUNTY FARM SUPPLY #12 HARRISO"   # truncated at 34 characters, as banks do
    assert first.refs == [{"xblnr": "90014021", "amount": Decimal("45210.00"), "source": "lockbox remittance stub"}]
    two_invoices = receipts[1]
    assert [x["xblnr"] for x in two_invoices.refs] == ["90014022", "90015010"]
    assert sum(x["amount"] for x in two_invoices.refs) == two_invoices.amount


def test_lockbox_deposit_gap_becomes_its_own_receipt():
    inbox = Inbox.load()
    gap = [r for r in inbox.receipts if r.channel == "LOCKBOX_GAP"]
    assert len(gap) == 1
    assert gap[0].amount == inbox.lockbox_deposit - inbox.lockbox_file_total == Decimal("2875.00")


# --------------------------------------------------------------- camt.054

def test_camt054_structured_remittance():
    [rem] = parse_camt054(one("camt054", "*.xml"))
    assert rem.channel == "camt054"
    assert rem.total == Decimal("19400.00")
    assert rem.refs == ["FED2612080D4471", "SWC-PAY-118842"]       # bank reference joins it to the BAI2 wire
    assert rem.display_name == "SHENANDOAH GRAIN & FEED, LLC"
    assert rem.on_behalf_of == "TRI-COUNTY FARM SUPPLY COOPERATIVE"  # ultimate debtor
    assert rem.lines == [{"xblnr": "90015020", "gross": Decimal("19400.00"), "paid": Decimal("19400.00"), "note": ""}]


# ---------------------------------------------------------------- EDI 820

def test_edi820_deduction_with_adjustment_code():
    rem = parse_edi820(one("edi820", "northfield_820_*.edi"))
    assert rem.sender == "NORTHFIELDMKT"
    assert rem.total == Decimal("507900")
    assert rem.refs == ["121000358000771"]
    assert rem.received == date(2026, 12, 8)
    [line] = rem.lines
    assert line["xblnr"] == "90038810"
    assert line["gross"] - line["paid"] == line["deduction"] == Decimal("5000")
    assert line["code"] == "CS"
    assert rem.deduction_ref == "DD-5521"


def test_edi820_third_party_payer_names_the_customer():
    rem = parse_edi820(one("edi820", "apex_*.edi"))
    assert rem.display_name == "APEX PAYMENT SVCS"
    assert rem.on_behalf_of == "HARBOR GRILL GROUP INC"
    assert sum(l["paid"] for l in rem.lines) == rem.total == Decimal("41850")


# ------------------------------------------------- email and portal export

def test_email_remittance_lines_partial_and_paging():
    keystone = parse_email(one("remittances", "keystone_*.eml"))
    assert keystone.sender == "keystonefoods.example"
    assert keystone.total == Decimal("45000.00")
    assert [l["note"] for l in keystone.lines] == ["", "", "PARTIAL"]
    valley = parse_email(one("remittances", "valleyfoods_*.eml"))
    assert valley.page == (1, 2)                                   # page 2 never arrived (S20)
    assert sum(l["paid"] for l in valley.lines) < valley.total


def test_email_flags_bank_change_request():
    lookalike = parse_email(one("remittances", "northfield_lookalike_*.eml"))
    assert lookalike.sender == "northfie1d-markets.example"
    assert lookalike.asks_bank_change is True
    assert parse_email(one("remittances", "bayside_*.eml")).asks_bank_change is False


def test_portal_export_groups_lines_by_payment():
    [rem] = parse_portal(one("portal", "*.csv"))
    assert rem.channel == "portal"
    assert rem.sender == "valleyfresh supplier portal"
    assert rem.refs == ["VF7781203"]
    assert sum(l["paid"] for l in rem.lines) == rem.total == Decimal("21550.00")
