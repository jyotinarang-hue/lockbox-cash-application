"""The optional language-model step: off by default, and never able to auto-post on its own."""
from __future__ import annotations

import pytest

from agent.llm import LanguageModel, NullModel, load_model
from agent.sources import Inbox

from .conftest import decide_all


class FakeModel:
    """Stands in for a real model adapter in tests."""
    name = "fake-model"

    def __init__(self, lines=(), narrative=None):
        self.lines, self.narrative, self.seen = list(lines), narrative, []

    def extract_remittance_lines(self, text):
        self.seen.append(text)
        return self.lines

    def rewrite_explanation(self, draft, facts):
        return self.narrative


def build():           # factory used by the LOCKBOX_LLM test below
    return FakeModel(narrative="plain words")


def test_default_is_offline_null_model(monkeypatch):
    monkeypatch.delenv("LOCKBOX_LLM", raising=False)
    assert isinstance(load_model(), NullModel)
    assert isinstance(NullModel(), LanguageModel)
    for value in ("", "none", "off"):
        assert isinstance(load_model(value), NullModel)


def test_model_is_loaded_from_environment(monkeypatch):
    monkeypatch.setenv("LOCKBOX_LLM", "tests.test_language_model:build")
    assert load_model().name == "fake-model"


def test_bad_spec_is_rejected():
    with pytest.raises(ValueError):
        load_model("no_colon_here")


def test_narrative_never_changes_the_decision(day1):
    _, with_model = decide_all(llm=FakeModel(narrative="Bayside paid two invoices."))
    for sid, d in with_model.items():
        assert d.action == day1[sid].action, sid
        assert d.applications == day1[sid].applications, sid
        assert d.explanation == day1[sid].explanation, sid        # the rule-based text is always kept
        assert d.as_dict()["narrative"] == "Bayside paid two invoices."


def test_model_extracted_lines_can_prepare_but_never_auto_post(day1):
    assert day1["S02"].action == "AUTO_POST"                    # parsed by the rules: posts on its own
    inbox = Inbox.load()
    email = next(m for m in inbox.remittances if m.source.endswith("bayside_remit_ACH-994102.eml"))
    original = [dict(l) for l in email.lines]
    email.lines = []                                             # pretend the parsers couldn't read it
    model = FakeModel(lines=[{"xblnr": l["xblnr"], "paid": str(l["paid"])} for l in original])
    _, decisions = decide_all(llm=model, inbox=inbox)
    d = decisions["S02"]
    assert model.seen, "the model should have been asked to read the email"
    assert d.action == "SUGGEST"
    assert [a["xblnr"] for a in d.applications] == [a["xblnr"] for a in day1["S02"].applications]
    assert "language model" in d.explanation


def test_malformed_model_output_is_dropped():
    inbox = Inbox.load()
    email = next(m for m in inbox.remittances if m.source.endswith("bayside_remit_ACH-994102.eml"))
    email.lines = []
    _, decisions = decide_all(llm=FakeModel(lines=[{"xblnr": "1"}, {"paid": "x"}, "junk"]), inbox=inbox)
    assert decisions["S02"].action != "AUTO_POST"
