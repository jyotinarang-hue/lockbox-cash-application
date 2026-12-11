# Lockbox Cash Application

**An AI-assisted cash application engine for lockbox, ACH, wire and remittance data posting to SAP.**
It decides **who paid** and **what they paid for**, chooses whether to post, suggest, park on
account or hand to a person, and explains every decision, under controls that are enforced in
code rather than in a prompt.

[![CI](https://github.com/jyotinarang-hue/lockbox-cash-application/actions/workflows/ci.yml/badge.svg)](https://github.com/jyotinarang-hue/lockbox-cash-application/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

> **Status: reference implementation on synthetic data, not production-certified.**
> It runs end to end on a fictional company's files and passes a 21-scenario evaluation. It has
> not been connected to a real bank or SAP system. Use it to learn, evaluate, prototype and
> start a design conversation, not to post real money as it stands.

---

## The problem: unapplied cash

When a customer pays, the money and the explanation travel separately. The bank sends an amount,
a truncated payer name and maybe a reference. The list of invoices arrives later, by EDI 820,
email, a supplier portal, a check stub, or not at all. SAP's standard lockbox and bank statement
matching clears the easy payments. Everything else lands in post-processing as **unapplied cash**:
analysts search mailboxes and portals, customers get dunned for invoices they already paid,
disputes start late, and DSO goes up.

Most of these failures repeat in a small number of patterns. This project names them, builds a test
file for each, and shows an agent that resolves what it safely can and declines to guess on the rest.

## The 16 gaps

| # | Gap | # | Gap |
|---|---|---|---|
| G1 | Name noise: store, DC, DBA or legal-entity names | G9 | Ambiguity: several customers or invoice sets fit |
| G2 | Truncation and OCR errors in the payer name | G10 | Duplicates and misdirected payments |
| G3 | Payer bank account not registered in SAP | G11 | Foreign-currency invoice paid in USD |
| G4 | Remittance arrives separately, sometimes days late | G12 | No remittance at all |
| G5 | Deductions and short-pays | G13 | Bank deposit and lockbox file disagree |
| G6 | Intermediary bank fees on wires | G14 | Untrusted remittances (lookalike domains, bank-change requests) |
| G7 | One payment for several related customers | G15 | Incomplete remittances that don't add up |
| G8 | Third-party payers | G16 | Structured ISO 20022 data lost in a BAI2-only import |

Each gap is explained, with where the data is lost, in [docs/gap-analysis.md](docs/gap-analysis.md).

## How it decides: the matching cascade

Two questions, two separate scores, because they fail separately:

- **Who paid?** (customer confidence)
- **What for?** (application confidence)

Signals are tried cheapest and most reliable first, and combined as independent evidence:

```
1. Ingest and normalize    BAI2, BAI lockbox, camt.054, EDI 820, email, portal export
2. Remittance join         trace / payment reference / bank reference; amount+date as last resort;
                           sender must be registered, lookalike domains go to security review
3. Deterministic keys      invoice number → open item (0.95), bank account → customer (0.90),
                           known ACH company ID (0.90)
4. Aliases and hierarchy   approved aliases (0.70), corporate group and payer partners
5. Probabilistic           name similarity, payment history (0.50), amount and subset-sum over open items
6. Language model          optional and off by default: only to read messy remittances or
                           word explanations, never the sole evidence for a posting
7. Decide                  policy table below → SAP posts, or a person decides
```

| Who paid | What for | Outcome |
|---|---|---|
| ≥ 0.97 | ≥ 0.95 | **AUTO_POST**: SAP clears it |
| ≥ 0.97 | < 0.80 | **POST_ON_ACCOUNT**: park it and re-run when a remittance arrives |
| ≥ 0.80 | ≥ 0.80 | **SUGGEST**: prepared posting, one-click analyst approval |
| < 0.80, or two candidates within 0.15 | | **EXCEPTION**: nothing posted, research |

**What the agent can never do**: change bank details or customer master data, write off a customer
deduction, post a document itself, or let a language model be the only evidence. There is no tool for
any of these, so no email or prompt can talk it into one. See [docs/controls.md](docs/controls.md).

## Quick start

Needs Python 3.10 or later. No packages, no API key, no network.

```
git clone https://github.com/jyotinarang-hue/lockbox-cash-application.git
cd lockbox-cash-application

python -m agent                      # the morning worklist: 21 receipts, 11 posted / 5 for approval / 2 on account / 3 for a person
python -m agent --explain S11        # how one decision was made: files, tool calls, evidence, explanation
python -m agent --eval               # score against the 21 scenarios (22/22 outcomes)
python -m agent --guardrails         # ask it to change a customer's bank details, and watch it refuse

python -m lockbox_service            # control room at http://localhost:8765: deliver files, watch SAP and the agent
python -m lockbox_service --simulate # play the whole day headless and check every outcome
```

Or install it, which adds the `lockbox-agent` and `lockbox-service` commands and the test tools:

```
pip install -e ".[test]"
python -m pytest
```

<!-- Screenshot placeholder: add docs/images/control-room.png (or a short GIF of "Play the day") and replace this comment with:
![Control room](docs/images/control-room.png) -->
> 📷 *Screenshot of the control room coming soon. Run `python -m lockbox_service` to see it live.*

## The 21 scenarios

The test pack is one business day at **Ridgeline Farms, Inc.**, a fictional poultry and agribusiness
company, with SAP extracts, bank files and remittances that reconcile to the cent, apart from one
deliberate break (S18).

| ID | Pattern | Gap | Expected outcome |
|---|---|---|---|
| S01 | Store-level name, truncated, invoice on stub | G1, G2 | AUTO_POST |
| S02 | ACH with no detail + emailed remittance quoting PO numbers | G4 | AUTO_POST |
| S03 | EDI 820 with a 5,000.00 spoiled-product deduction | G5 | AUTO_POST + dispute case |
| S04 | Wire from a bank account not in SAP | G3 | AUTO_POST + master-data change request |
| S05 | one check for two related customers | G7 | AUTO_POST (split) |
| S06 | Two customers fit equally | G9 | EXCEPTION |
| S07 | Duplicate of an already-cleared invoice | G10 | POST_ON_ACCOUNT + flag |
| S08 | Wire with a 25.00 intermediary fee | G6 | AUTO_POST + write-off within tolerance |
| S09 | Partial payment; amount-only match would be wrong | G9 | AUTO_POST (partial) |
| S10 | Payment service pays for a restaurant group | G8 | AUTO_POST + third-party alias proposal |
| S11 | Remittance arrives 3 days after the cash | G4, G9 | POST_ON_ACCOUNT → AUTO_POST |
| S12 | Check net of a credit memo | G5 | AUTO_POST |
| S13 | OCR-damaged, truncated name, no invoice | G1, G2 | SUGGEST |
| S14 | Unknown payer, probably misdirected | G10 | EXCEPTION |
| S15 | Remittance only in the customer's supplier portal | G4 | AUTO_POST |
| S16 | CAD invoice paid in USD; 102.00 exchange-rate difference | G11 | SUGGEST |
| S17 | Lockbox check with no remittance stub | G12 | SUGGEST |
| S18 | Lockbox deposit 2,875.00 more than the lockbox file | G13 | EXCEPTION + bank inquiry |
| S19 | Lookalike-domain email asks to redirect refunds | G14 | SUGGEST + security review |
| S20 | Remittance lines don't add up (page 2 missing) | G15 | SUGGEST |
| S21 | Wire with structured ISO 20022 remittance in camt.054 | G16 | AUTO_POST |

Expected outcomes, inputs and an illustrative trace for each are in `scenarios/scenarios.json`.
Test your own engine against them: feed it `data/bank/` with `data/sap/` as lookup data and compare
with each scenario's `expected` block.

## What's in the repository

```
agent/              the decision engine: parsers, tools and permission layer, decision loop, CLI
lockbox_service/    the engine as a service: inbound interfaces, mock SAP, clock, control room, audit log
data/sap/           SAP extracts (customers, banks, open and cleared items, aliases, history, tolerances, ...)
data/bank/          BAI2, BAI lockbox, camt.054, EDI 820, remittance emails, portal export
scenarios/          the 21 scenarios with expected outcomes
tools/generate.py   regenerates the whole test pack and checks that it reconciles
mockups/            a clickable analyst workbench mockup (open workbench.html)
tests/              parsers, cascade, controls, language-model hook, scenarios, service
docs/               gap analysis, architecture, controls, operating model, file formats,
                    SAP integration, language models
```

## Documentation

| Document | What it covers |
|---|---|
| [Gap analysis](docs/gap-analysis.md) | The three data streams and where each of the 16 gaps loses information |
| [Architecture](docs/architecture.md) | Two scores, decision policy, cascade, tools, evidence record, version 2 and 3 improvements |
| [Controls](docs/controls.md) | Hard rules, segregation of duties, monitoring, data protection |
| [SAP integration](docs/sap-integration.md) | Design notes for handing decisions to S/4HANA: enriched lockbox file, payment advices and statement post-processing, released APIs |
| [Language models](docs/language-models.md) | How to plug in a model, and the limits the code enforces |
| [Operating model](docs/operating-model.md) | Who owns thresholds, aliases, parsers, calibration and audit |
| [File formats](docs/file-formats.md) | BAI2, lockbox, EDI 820, camt.054 and SAP extract layouts |
| [Agent](agent/README.md) and [service](lockbox_service/README.md) | How each part is built and its honest limits |

## Honest limits

- **Synthetic data.** The evaluation proves the engine handles these 21 patterns, not that it is ready for
  a real bank file. File layouts are realistic but simplified; confirm them against your bank's specs and
  your SAP configuration.
- **Hand-set weights and thresholds.** They are design values, not trained or calibrated on real history.
  [docs/architecture.md](docs/architecture.md) describes how to calibrate them.
- **Mock SAP.** Postings go to an in-memory mock. The SAP integration page is design notes, not a tested
  integration.
- **Single-user local service** with no login. Don't expose it to a network.

## Contributing, security and citation

Contributions are welcome: new scenarios, bank formats, and corrections from people who run cash
application. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md).
Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

If you use this project or its scenario pack in your work, please cite it. GitHub's **Cite this
repository** button reads [CITATION.cff](CITATION.cff).

## License

[Apache License 2.0](LICENSE). Copyright 2026 Jyoti Narang.

Ridgeline Farms and all its customers, people, account numbers, invoices and IDs are fictional; any
resemblance to a real organization is unintended. Routing numbers are public ABA numbers used only as
placeholders. SAP and S/4HANA are trademarks of SAP SE; this project is independent and not affiliated
with or endorsed by SAP SE.
