"""Shared fixtures. Tests run fully offline: no language model, no network."""
from __future__ import annotations

import os
import tempfile
from datetime import date

import pytest

# Before any lockbox_service import: keep the service's runtime folder out of the repo.
os.environ.setdefault("LOCKBOX_RUNTIME", os.path.join(tempfile.gettempdir(), "lockbox-pytest-runtime"))
os.environ.pop("LOCKBOX_LLM", None)

from agent.__main__ import scenarios  # noqa: E402
from agent.agent import CashApplicationAgent  # noqa: E402
from agent.sources import DATA, Inbox, SapData  # noqa: E402

DAY1 = date(2026, 12, 8)
DAY3 = date(2026, 12, 11)
BANK = DATA / "bank"


def decide_all(as_of=DAY1, sap=None, llm=None, inbox=None):
    """Run the agent and return (agent, {scenario id: decision})."""
    agent = CashApplicationAgent(sap, llm=llm)
    decisions = agent.run(inbox or Inbox.load(), as_of)
    by_amount = scenarios()
    return agent, {by_amount[d.receipt.amount]["id"]: d for d in decisions if d.receipt.amount in by_amount}


@pytest.fixture(scope="session")
def day1():
    return decide_all()[1]


@pytest.fixture(scope="session")
def day1_agent():
    return decide_all()[0]


@pytest.fixture()
def sap():
    return SapData.load()
