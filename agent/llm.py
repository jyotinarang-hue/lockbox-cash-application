"""Optional language-model step, off by default.

The agent's decisions come from evidence rules and SAP data. A language model is
allowed at two edges only, and neither can move money on its own:

1. **Remittance extraction.** When a remittance email has no lines the parsers can
   read, a model may turn its text into invoice lines. Every line is still looked
   up in SAP open items, and a receipt whose application rests on model-extracted
   lines can never auto-post: the best it can reach is SUGGEST, for a person.
2. **Narrative.** A model may rewrite the rule-based explanation for an analyst.
   The rule-based explanation is always kept; the model text is stored next to it
   as ``narrative`` and has no effect on the decision.

With no model configured (the default) the agent runs fully offline and gives the
same result every time. To plug one in, write a class with the two methods of
``LanguageModel`` and point ``LOCKBOX_LLM`` (or ``python -m agent --llm``) at a
factory, for example ``LOCKBOX_LLM=my_adapters.models:build``. See
``docs/language-models.md``.
"""
from __future__ import annotations

import importlib
import os
from typing import Protocol, runtime_checkable


@runtime_checkable
class LanguageModel(Protocol):
    name: str

    def extract_remittance_lines(self, text: str) -> list[dict]:
        """Return [{"xblnr": "90012345", "paid": "1234.50", "gross": "1234.50"}] or []."""

    def rewrite_explanation(self, draft: str, facts: dict) -> str | None:
        """Return analyst-friendly text, or None to keep the draft."""


class NullModel:
    """The default: no model, no network, deterministic."""

    name = "none"

    def extract_remittance_lines(self, text: str) -> list[dict]:
        return []

    def rewrite_explanation(self, draft: str, facts: dict) -> str | None:
        return None


_cache: dict[str, LanguageModel] = {}


def load_model(spec: str | None = None) -> LanguageModel:
    """Build the model named by ``spec`` or ``$LOCKBOX_LLM`` ("module:factory"); NullModel if neither is set."""
    spec = (spec if spec is not None else os.environ.get("LOCKBOX_LLM", "")).strip()
    if not spec or spec.lower() in ("none", "off", "0"):
        return NullModel()
    if spec not in _cache:
        module, _, attr = spec.partition(":")
        if not attr:
            raise ValueError(f"LOCKBOX_LLM must look like 'package.module:factory', got '{spec}'")
        model = getattr(importlib.import_module(module), attr)()
        if not isinstance(model, LanguageModel):
            raise TypeError(f"{spec} did not return an object with extract_remittance_lines and rewrite_explanation")
        _cache[spec] = model
    return _cache[spec]
