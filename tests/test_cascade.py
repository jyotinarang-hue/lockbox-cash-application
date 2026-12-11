"""The matching cascade: strong keys first, two separate scores, and the outcome table."""
from __future__ import annotations

from decimal import Decimal

import pytest

from agent.agent import AUTO_APPLICATION, AUTO_CUSTOMER, SUGGEST_MIN, WEIGHT, CashApplicationAgent, Decision, combine
from agent.sources import Receipt
from agent.tools import norm


def kinds(d, kunnr):
    return {e[1] for e in d.evidence if e[0] == kunnr}


def test_signals_combine_as_independent_evidence():
    assert combine([]) == 0.0
    assert combine([0.95]) == 0.95
    assert combine([0.95, 0.90]) == pytest.approx(0.995)
    assert combine([0.5, 0.5]) == 0.75          # two weak signals never reach the auto-post bar
    assert combine([0.5, 0.5]) < AUTO_CUSTOMER


def test_invoice_number_outranks_name():
    assert WEIGHT["invoice"] > WEIGHT["bank_account"] > WEIGHT["name"] > WEIGHT["history"]


def test_name_normalisation_strips_noise():
    assert norm("Tri-County Farm Supply #12, Inc.") == "TRI COUNTY FARM SUPPLY"
    assert norm("The Harbor Grill Co.") == "HARBOR GRILL"


@pytest.mark.parametrize("c, a, action", [
    (0.99, 0.99, "AUTO_POST"),
    (AUTO_CUSTOMER, AUTO_APPLICATION, "AUTO_POST"),
    (0.99, 0.90, "SUGGEST"),          # certain who, fairly sure what
    (0.99, 0.40, "POST_ON_ACCOUNT"),  # certain who, ambiguous what (S11)
    (0.90, 0.99, "SUGGEST"),
    (0.90, 0.50, "EXCEPTION"),
    (0.50, 0.99, "EXCEPTION"),
])
def test_outcome_table(c, a, action, sap):
    agent = CashApplicationAgent(sap)
    d = Decision(Receipt(ref="T", channel="ACH", amount=Decimal("100"), value_date=None))
    d.customer_confidence, d.application_confidence, d.customers = c, a, ["100345"]
    agent._choose_outcome(d)
    assert d.action == action
    assert SUGGEST_MIN == 0.80


def test_s01_invoice_on_stub_identifies_customer_despite_truncated_name(day1):
    d = day1["S01"]
    assert d.action == "AUTO_POST" and d.customers == ["100345"]
    assert "invoice" in kinds(d, "100345")


def test_s02_ach_joined_to_emailed_remittance_by_trace(day1):
    d = day1["S02"]
    assert d.remittance is not None and d.remittance.channel == "email"
    assert "joined by reference" in d.remittance_note
    assert [a["xblnr"] for a in d.applications] == ["90021004", "90021005"]   # PO numbers mapped to our invoices


def test_s05_split_across_corporate_group(day1):
    d = day1["S05"]
    assert sorted(d.customers) == ["100345", "100346"]
    assert sum(Decimal(a["amount"]) for a in d.applications) == d.receipt.amount


def test_s06_tie_between_two_customers_is_an_exception(day1):
    d = day1["S06"]
    assert d.action == "EXCEPTION" and d.customers == [] and d.applications == []
    assert d.unapplied == d.receipt.amount


def test_s09_partial_payment_uses_remittance_not_amount(day1):
    types = {a["xblnr"]: a["type"] for a in day1["S09"].applications}
    assert types["90045012"] == "partial"


def test_s11_two_scores_fail_separately_then_late_remittance_clears(day1):
    d = day1["S11"]
    assert d.customer_confidence >= AUTO_CUSTOMER and d.application_confidence < SUGGEST_MIN
    assert d.action == "POST_ON_ACCOUNT" and d.on_account == d.receipt.amount
    from .conftest import DAY3, decide_all
    later = decide_all(DAY3)[1]["S11"]
    assert later.action == "AUTO_POST"
    assert sorted(a["xblnr"] for a in later.applications) == ["90052011", "90052012"]


def test_s12_credit_memo_nets_against_invoice(day1):
    types = {a["type"] for a in day1["S12"].applications}
    assert types == {"clear", "credit_memo"}


def test_s21_camt054_structured_remittance_posts_wire(day1):
    d = day1["S21"]
    assert d.action == "AUTO_POST" and d.remittance.channel == "camt054"


def test_every_application_adds_up_to_the_payment(day1):
    for sid, d in day1.items():
        if d.action in ("AUTO_POST", "SUGGEST"):
            assert sum(Decimal(a["amount"]) for a in d.applications) == d.receipt.amount, sid


def test_decisions_are_deterministic():
    from .conftest import decide_all
    first = {k: v.as_dict() for k, v in decide_all()[1].items()}
    second = {k: v.as_dict() for k, v in decide_all()[1].items()}
    assert first == second
