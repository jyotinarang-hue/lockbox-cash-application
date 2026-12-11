# Plugging In a Language Model

The engine runs **without any language model by default**: no API key, no network, the same
answer every time. That is deliberate for the parts that move money. A model is allowed at two
edges only, and the code enforces the limits.

| Step | What the model does | Limit enforced in code |
|---|---|---|
| Remittance extraction | Reads a remittance email the rule-based parsers couldn't, and returns invoice lines | Every line is still looked up in SAP open items. A receipt whose application rests on model-extracted lines can reach SUGGEST at most, never AUTO_POST (control 4 in [controls.md](controls.md)). Malformed lines are dropped. |
| Narrative | Rewrites the rule-based explanation for an analyst | Stored as `narrative` next to the rule-based `explanation`, which is always kept. It cannot change the decision. |

## The interface

`agent/llm.py` defines it:

```python
class LanguageModel(Protocol):
    name: str
    def extract_remittance_lines(self, text: str) -> list[dict]: ...
        # [{"xblnr": "90012345", "paid": "1234.50", "gross": "1234.50"}], or [] if unsure
    def rewrite_explanation(self, draft: str, facts: dict) -> str | None: ...
        # facts: action, customers, confidences, applications, follow_ups
```

## Writing an adapter

Put the adapter in your own package and use whichever provider and SDK your organization has
approved. A minimal shape:

```python
# my_adapters/models.py
import json

class MyModel:
    name = "my-approved-model"

    def __init__(self, client):
        self.client = client          # your provider's SDK client, configured from env vars

    def extract_remittance_lines(self, text):
        prompt = ("Extract the invoices this remittance pays. Reply with JSON only: "
                  '[{"xblnr": "...", "paid": "0.00", "gross": "0.00"}]. '
                  "Use [] if you are not sure.\n\n" + text)
        try:
            return json.loads(self.client.complete(prompt))
        except (ValueError, TypeError):
            return []                 # anything unexpected: no lines, never a guess

    def rewrite_explanation(self, draft, facts):
        return self.client.complete("Rewrite for an AR analyst in two sentences. "
                                    "Do not add facts.\n\n" + draft)

def build():
    from my_provider_sdk import Client   # placeholder for your approved SDK
    return MyModel(Client())
```

Then turn it on for one run, or for the service:

```
python -m agent --llm my_adapters.models:build
LOCKBOX_LLM=my_adapters.models:build python -m lockbox_service     # PowerShell: $env:LOCKBOX_LLM="my_adapters.models:build"
```

Leave `LOCKBOX_LLM` unset (or set it to `none`) to go back to the offline default. The tests in
`tests/test_language_model.py` use a fake adapter and show both limits holding.

## Before you use a model with real data

- **Data protection.** Send only what the step needs. The extraction step sends the email body;
  the narrative step sends the decision summary, never full bank account numbers. Check that your
  provider contract, data residency and retention settings meet your company's policy.
- **Evaluation.** Run `python -m agent --eval` with the adapter switched on. The score must not drop.
  Add scenarios for the messy formats you actually receive.
- **Logging.** Record the model name and version with each decision that used it, so the evidence
  record shows which lines came from a model.
