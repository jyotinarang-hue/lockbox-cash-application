# Contributing

Thank you for helping. This project is most useful when it reflects how cash application really
breaks in practice, so new scenarios, parsers for other bank formats and corrections from people
who run AR and treasury operations are especially welcome.

## Ground rules

- **Synthetic data only.** Never add real customer, bank, employer or client data, not even
  "anonymized" extracts. Describe the pattern instead, and model it with the fictional
  Ridgeline Farms company in `tools/generate.py`.
- **Controls are not negotiable.** A change must not give the agent a way to change bank
  details or master data, write off a customer deduction, post a document directly, or let a
  language model be the only evidence for a posting. See [docs/controls.md](docs/controls.md).
- **Standard library only** for the engine and service, so it runs anywhere without installs
  or API keys. Optional integrations belong behind an adapter (see `agent/llm.py`).

## Development setup

```
git clone https://github.com/jyotinarang-hue/lockbox-cash-application.git
cd lockbox-cash-application
python -m venv .venv
.venv\Scripts\activate          # Windows;  source .venv/bin/activate on macOS/Linux
pip install -e ".[test]"
```

Before you open a pull request, all three must pass:

```
python -m pytest
python -m agent --eval
python -m lockbox_service --simulate
```

## Adding a scenario

1. Add the data and the expected outcome to `tools/generate.py`, then run `python tools/generate.py`.
   The generator checks that bank totals reconcile and that every scenario's applications plus
   on-account and unapplied amounts equal the payment.
2. Run `python -m agent --eval`. If the agent fails the new scenario, change the agent, not the
   expectation, unless the expectation was wrong.
3. Add or extend a test in `tests/` for the control or parser the scenario exercises.
4. Add the scenario to the table in `README.md` and, if it shows a new gap, to `docs/gap-analysis.md`.

## Pull requests

- Keep each pull request to one change, with a short description of the business case.
- Update `CHANGELOG.md` under an "Unreleased" heading.
- By contributing you agree that your contribution is licensed under the Apache License 2.0.

## Reporting problems

Open an issue with the command you ran, what you expected and what happened. For anything that
could be a security weakness, follow [SECURITY.md](SECURITY.md) instead.
