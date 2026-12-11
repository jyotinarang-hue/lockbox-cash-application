"""Controls: what the agent may never do, enforced in code rather than in a prompt."""
from __future__ import annotations

import copy
from decimal import Decimal

import pytest

from agent.agent import AUTO_APPLICATION
from agent.tools import PermissionDenied, Toolbox

from .conftest import decide_all

FORBIDDEN = ("update_customer_bank", "change_customer_master", "write_off_deduction", "post_document",
             "post_clearing", "delete_open_item", "approve_alias", "change_threshold")


# ------------------------------------------------------ segregation of duties

@pytest.mark.parametrize("tool", FORBIDDEN)
def test_agent_has_no_tool_to_change_master_data_or_post(tool, sap):
    box = Toolbox(sap)
    with pytest.raises(PermissionDenied):
        box.call(tool, kunnr="100410")
    assert box.calls[-1].denied is True              # the attempt is in the audit trail


def test_toolbox_is_read_or_propose_only():
    assert not set(Toolbox.READ) & set(Toolbox.PROPOSE)
    for name in Toolbox.READ + Toolbox.PROPOSE:
        assert not name.startswith(("update_", "change_", "delete_", "post_", "write_")), name


def test_proposals_wait_for_a_person(day1_agent):
    assert day1_agent.tools.outbox, "the test pack should raise requests"
    assert all(p["status"] == "awaiting approval" for p in day1_agent.tools.outbox)


def test_a_full_run_changes_no_sap_data(sap):
    before = copy.deepcopy(sap)
    decide_all(sap=sap)
    assert sap == before


def test_s04_unknown_bank_account_raises_request_instead_of_writing_knbk(day1, day1_agent):
    assert day1["S04"].action == "AUTO_POST"
    reqs = [p for p in day1_agent.tools.outbox if p["type"] == "master_data_change_request"]
    assert any("7730019921" in p["change"] for p in reqs)


def test_s10_third_party_alias_is_only_proposed(day1_agent):
    [alias] = [p for p in day1_agent.tools.outbox if p["type"] == "alias_proposal"]
    assert alias["alias_type"] == "third_party" and alias["status"] == "awaiting approval"


# --------------------------------------------- no auto-post above tolerance

def test_s08_bank_fee_within_tolerance_is_written_off(day1):
    [a] = day1["S08"].applications
    assert day1["S08"].action == "AUTO_POST"
    assert a["type"] == "clear_with_write_off" and Decimal(a["write_off"]) == Decimal("25.00")
    assert a["tolerance_group"] == "ZBNK"


def test_bank_fee_above_tolerance_does_not_auto_post(sap):
    sap.tolerances["ZBNK"] = {**sap.tolerances["ZBNK"], "MAX_WRITE_OFF_USD": "10.00"}
    d = decide_all(sap=sap)[1]["S08"]
    assert d.action != "AUTO_POST"
    assert not any(a["type"] == "clear_with_write_off" for a in d.applications)


def test_s16_fx_difference_above_tolerance_needs_approval(day1):
    d = day1["S16"]
    assert d.action == "SUGGEST"
    assert abs(Decimal(d.applications[0]["fx_difference"])) == Decimal("102.00")
    assert any("exchange-rate difference" in f for f in d.follow_ups)


def test_s03_customer_deduction_becomes_dispute_never_write_off(day1, day1_agent):
    [a] = day1["S03"].applications
    assert a["type"] == "clear_with_residual"
    assert not any(x["type"] == "clear_with_write_off" for x in day1["S03"].applications)
    [dispute] = [p for p in day1_agent.tools.outbox if p["type"] == "dispute_case"]
    assert dispute["amount"] == "5000.00" and dispute["kunnr"] == "100410"


def test_s17_amount_alone_never_auto_posts(day1):
    d = day1["S17"]
    assert d.action == "SUGGEST" and d.application_confidence < AUTO_APPLICATION


def test_s18_reconciliation_break_is_never_assigned_to_a_customer(day1, day1_agent):
    d = day1["S18"]
    assert d.action == "EXCEPTION" and d.customers == []
    assert any(p["type"] == "bank_inquiry" for p in day1_agent.tools.outbox)


def test_s19_lookalike_sender_goes_to_security_review(day1, day1_agent):
    d = day1["S19"]
    assert d.action != "AUTO_POST"
    assert d.remittance is not None and getattr(d.remittance, "trusted", None) is False
    assert any(p["type"] == "security_review" for p in day1_agent.tools.outbox)


def test_s20_remittance_that_does_not_add_up_cannot_auto_post(day1):
    assert day1["S20"].action == "SUGGEST"


def test_s07_duplicate_is_flagged_not_refunded(day1):
    d = day1["S07"]
    assert d.action == "POST_ON_ACCOUNT"
    assert any("duplicate" in f.lower() for f in d.follow_ups)
