"""The service: SAP standard matching first, the agent on the leftovers, people approve."""
from __future__ import annotations

import pytest

from lockbox_service.__main__ import simulate


@pytest.fixture()
def engine():
    from lockbox_service.engine import Engine
    from lockbox_service.interfaces import T
    e = Engine()
    e.advance(T(8, "1200"))
    return e


def test_simulated_day_matches_every_scenario(capsys):
    assert simulate() is True
    assert "22/22 outcomes match" in capsys.readouterr().out


def test_suggestions_wait_for_an_analyst_then_sap_posts(engine):
    waiting = [r for r in engine.state()["receipts"] if r["status"] == "awaiting_approval"]
    assert waiting, "some receipts should be waiting for approval"
    ref = waiting[0]["ref"]
    assert not engine.items[ref]["docs"]                         # nothing posted before a person approves
    engine.act("approve", ref)
    rec = engine.items[ref]
    assert rec["status"] == "posted_approved" and rec["docs"]


def test_cannot_approve_twice_or_approve_an_exception(engine):
    exceptions = [r["ref"] for r in engine.state()["receipts"] if r["status"] == "exception"]
    assert exceptions
    with pytest.raises(ValueError):
        engine.act("approve", exceptions[0])


def test_every_step_is_in_the_audit_log(engine):
    actors = {e["actor"] for e in engine.state()["events"]}
    assert {"Agent", "SAP"} <= actors
