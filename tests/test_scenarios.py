"""The 21-scenario evaluation, the same check CI runs with `python -m agent --eval`."""
from __future__ import annotations

import json
from decimal import Decimal

from agent.__main__ import evaluate
from agent.sources import ROOT

PACK = json.loads((ROOT / "scenarios" / "scenarios.json").read_text(encoding="utf-8"))


def test_pack_has_21_scenarios_that_balance():
    scenarios = PACK["scenarios"]
    assert len(scenarios) == 21
    assert len({s["id"] for s in scenarios}) == 21
    for s in scenarios:
        exp = s["expected"]
        applied = sum(Decimal(a["amount"]) for a in exp.get("applications", []))
        rest = sum(Decimal(exp.get(k) or 0) for k in ("on_account", "unapplied"))
        assert applied + rest == Decimal(s["payment"]["amount"]), s["id"]


def test_agent_matches_all_expected_outcomes(capsys):
    assert evaluate() is True
    assert "22/22 expected outcomes matched" in capsys.readouterr().out


def test_all_four_outcomes_are_exercised(day1):
    assert {d.action for d in day1.values()} == {"AUTO_POST", "SUGGEST", "POST_ON_ACCOUNT", "EXCEPTION"}
