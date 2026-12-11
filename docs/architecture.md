# Agent Architecture

## 1. Two questions, two confidence scores

| Question | Output | Confidence |
|---|---|---|
| **Identification:** who paid? | One or more SAP customers (KUNNR) | `customer_confidence` |
| **Application:** what did they pay? | Invoices, credit memos, partials, residuals, write-offs | `application_confidence` |

They're separate because they fail separately. In S11 the customer is certain (0.97) but the application is ambiguous (0.40). The right action is "post on account and wait", which a single score can't express.

## 2. Decision policy

| Customer conf. | Application conf. | Action |
|---|---|---|
| ≥ 0.97 | ≥ 0.95 | **AUTO_POST**: post and clear |
| ≥ 0.97 | < 0.95 | **POST_ON_ACCOUNT**: keep watching for remittance |
| 0.80 – 0.97 | any | **SUGGEST**: prepared posting, one-click approval |
| < 0.80 or tie (margin < 0.15) | any | **EXCEPTION**: research |

The thresholds here are starting values. **Calibrate them on history** (see §6) and allow overrides per customer and amount band, for example a lower auto-post ceiling above $250k.

## 3. Pipeline: cheap and reliable signals first

```
            ┌────────────────────────────────────────────────────────────┐
 Inputs     │ BAI2 statement │ Lockbox file │ EDI 820 │ Emails/PDF/portal │
            └───────┬────────────────────────────────────────────────────┘
                    ▼
 1. Ingest & normalize   parse formats → one Payment model; normalize names
                         (strip #store, suffixes, punctuation; OCR I/L, 0/O fixes)
                    ▼
 2. Remittance join      link payment ↔ remittance via trace / customer ref /
                         amount + date window; keep unjoined remittances in a queue
                    ▼
 3. Deterministic keys   a) invoice refs → BSID (and BSAD for duplicates)
                         b) bank account → KNBK
                         c) ACH company ID / wire originator → history
                    ▼
 4. Alias & hierarchy    alias table; corporate group (KONZS) / payer relations
                    ▼
 5. Probabilistic        fuzzy + embedding name similarity; amount / subset-sum
                         over open items; location tokens; history patterns
                    ▼
 6. LLM reasoning        only for: unstructured remittance extraction, tie
                         explanation, analyst notes. Never the sole evidence.
                    ▼
 7. Decide & act         policy table above → posting proposal + evidence record
```

Most volume is resolved in steps 1–4. That makes it cheap, fast and fully explainable.

## 4. Agent tools (function calls)

| Tool | Reads/writes | Notes |
|---|---|---|
| `parse_bank_file(file)` | read | BAI2, lockbox, 820 → Payment model |
| `extract_remittance(document)` | read | LLM + layout parsing for email/PDF; returns invoices with amounts and **source spans** |
| `find_open_items(refs / kunnr / amount)` | read | BSID / ACDOCA open items; also cleared items for duplicate checks |
| `lookup_bank_account(routing, account)` | read | KNBK |
| `lookup_alias(text)` / `similar_customers(text)` | read | alias table + vector index |
| `subset_sum(kunnr, amount, tolerance)` | read | bounded search over open items; returns **all** combinations that fit |
| `propose_posting(payment, decision)` | write (draft) | creates a draft clearing proposal, e.g. in the lockbox post-processing queue |
| `post_clearing(proposal_id)` | write | only allowed when the policy says AUTO_POST, or after analyst approval |
| `request_master_data_change(...)` | write (request) | creates a change request; **never** writes KNBK/KNA1 directly |
| `propose_alias(...)` | write (request) | goes to the approval queue |
| `create_dispute(...)` | write | for deductions |

## 5. Evidence record (one per payment)

Every decision stores: inputs (file and record positions), each signal with its result and source span, candidate customers with scores (including rejected ones), chosen combination and other combinations considered, policy rule applied, model versions, and approver if any. The workbench reads this record and auditors read the same record.

`scenarios/scenarios.json` → `trace` shows the shape.

## 6. Learning loop and calibration

- Analyst approvals and corrections are labels. Re-fit confidence calibration every week (isotonic or Platt on signal features) so that a 0.97 actually means about 97% correct.
- Measure the **reversal rate** of auto-posted items. That's the real accuracy metric. If it goes above target, automatically raise thresholds.
- Aliases learned from approvals: record who approved them and when, expire them after 18 months unused, and use a separate `third_party` type that never identifies a customer on its own.

## 7. SAP integration points

| Purpose | S/4HANA | ECC |
|---|---|---|
| Bank statement import | FF_5 / Manage Bank Statements (Fiori) | FF_5 |
| Lockbox import | FLB2 | FLB2 |
| Post-processing | FLBP (lockbox), FEBAN (statement) | same |
| Open items | ACDOCA (BSID/BSAD remain as compatibility views) | BSID / BSAD |
| Clearing | Post with clearing (FB05 / F-28 logic via API) | FB05 / F-28 / BAPI |
| Disputes | Dispute Management (UDM) | FSCM UDM |
| Master data changes | MDG change request / workflow | change workflow |

Recommended pattern: let SAP import and post as usual. The agent works on the **post-processing queue** (items not cleared) and writes proposals back. This keeps SAP as the system of record and limits what the agent can touch.

## 8. Version 2 improvements

These came out of comparing the design with HighRadius and SAP Cash Application. The core principles don't change: two scores, declining to guess, no master-data writes, one evidence record.

| # | Improvement | What changes | Scenario |
|---|---|---|---|
| 1 | **Pluggable remittance sources** | One `remittance_source` interface for email, EDI 820, portal exports, RPA downloads and third-party capture services. All feed the same remittance-join step. No portal scrapers are built in. | S15 |
| 2 | **History signal** | Learned payer patterns: ACH originator ID per customer, payment channel, usual days from invoice to payment, usual remittance delay. Adds confidence; never decides alone. | S11, S15, S17 |
| 3 | **SAP Cash Application as a signal** | Where licensed, its match proposal is one more input to the cascade, not a second matcher. | – |
| 4 | **Deduction pre-coding** | Map 820 ADX and email reason text to OBBE reason codes; open the dispute case pre-filled with the remittance attached. Still never written off. | S03 |
| 5 | **Feedback loop** | Repeated analyst overrides become alias proposals for the AR lead; weekly calibration of both scores against shadow and approval outcomes. | S10, S13 |
| 6 | **On-account sweeper** | Re-evaluates on-account items whenever a new remittance arrives, not just once. | S11 |
| 7 | **FX and reconciliation checks** | Exchange-rate difference detection; deposit-vs-file reconciliation before any lockbox item is processed. | S16, S18 |
| 8 | **Amount-only cap** | An application based on amount alone is capped below the auto-post threshold. | S17 |

New tools:

| Tool | Reads/writes | Notes |
|---|---|---|
| `fetch_remittances(source, since)` | read | Adapter per source; returns documents with source references |
| `payer_history(payer_keys)` | read | Pattern features from cleared payments |
| `reconcile_deposit(bai2_115, lockbox_file)` | read | Runs before item processing; returns breaks |
| `cash_app_proposal(payment)` | read | SAP Cash Application proposal, where available |
| `sweep_on_account(kunnr)` | write (draft) | Re-runs the cascade for on-account items with new remittances |

## 9. Version 3 improvements

These came from an outside architecture review and from changes in the payments landscape: Fedwire moved to ISO 20022 in July 2025, and banks are starting to offer camt.052/053/054 reporting next to BAI2. The principles still don't change.

| # | Improvement | What changes | Scenario |
|---|---|---|---|
| 1 | **One weighted score, not a waterfall** | Every signal adds weighted evidence to the two scores. The order of steps is only for cost (cheap lookups first); a weak early signal never blocks a strong later one. | all |
| 2 | **Remittance checksum** | Remittance lines less discounts and deductions must equal the payment. Pass raises application confidence; fail blocks auto-post and names the gap. | S20 |
| 3 | **Sender trust** | Email remittances count only from registered sender domains (`remittance_senders.csv`). Lookalike domains are excluded and logged. | S19 |
| 4 | **Fraud signals** | Requests to change bank details or redirect refunds go to treasury/security review, never to the analyst queue. | S19 |
| 5 | **ISO 20022 input** | A camt.054 (or camt.053) adapter reads structured remittance (`RmtInf/Strd`), debtor and ultimate debtor, and joins it to the BAI2 line by bank reference. BAI2 stays supported. | S21 |
| 6 | **Customer deduction codes** | A per-customer table maps each customer's short-pay codes to OBBE reason codes, and separates cash discount (payment terms) from deductions. | S03 |
| 7 | **Payer partners** | KNVP payer partner functions are read alongside KONZS, so a central payer can be resolved to the sold-to accounts it pays for. | S05, S21 |
| 8 | **Approved recalibration** | A nightly replay of analyst decisions recommends threshold changes; the AR lead approves within bands set by finance controls. | – |
| 9 | **Event-driven sweeper** | The on-account sweeper runs when a remittance arrives, not on a batch schedule. | S11 |

New tools:

| Tool | Reads/writes | Notes |
|---|---|---|
| `verify_sender(message)` | read | Domain, SPF/DKIM result and registry check; returns trusted / untrusted / lookalike |
| `remittance_checksum(remittance, payment)` | read | Returns pass/fail and the gap amount |
| `read_iso20022(camt_file)` | read | Parses camt.052/053/054 entries with structured remittance |
| `raise_security_review(evidence)` | write (case) | For bank-detail and refund requests |

Where SAP's own agents fit: SAP lists AR-related Joule agents (for example dispute resolution and, under its Recurring Receivables Assistant, payment matching for contract accounting). Where a client licenses them, treat their proposals like SAP Cash Application's: one more signal, inside the same controls.

Operating model: see [operating-model.md](operating-model.md).
