# Handing Results to SAP S/4HANA

> **Design notes, not a tested integration.** Everything on this page describes how a real
> deployment *could* hand the agent's decisions to SAP. None of it has been tested against an SAP
> system in this project: the code here posts only to a mock SAP (`lockbox_service/sap.py`).
> Transaction codes, programs, IDoc types and API names vary by release, edition (private cloud,
> public cloud, on-premise, ECC) and configuration. **Verify each option against the customer's
> system, the SAP Business Accelerator Hub (api.sap.com) and the customer's own lockbox and
> bank statement configuration before you build on it.**

## The principle: SAP posts, the agent proposes

The agent never posts a document itself (see [controls.md](controls.md)). It returns a decision:
the customer, the invoices, any residual, write-off or dispute, and the evidence. The integration
turns that decision into something SAP processes **under its own posting controls**: tolerance
groups, authorizations, document splitting, period checks and the audit trail.

```
Bank / customer files ──► SAP standard import (FLB2, bank statement import)
                                  │
                         cleared ─┤─ not cleared (post-processing queue)
                                  │            │
                                  │      agent reads the queue + SAP data (read-only)
                                  │            │
                                  │      decision + evidence record
                                  │            │
                                  │   ┌────────┴──────────┬──────────────────────┐
                                  │   ▼                   ▼                      ▼
                                  │ Option A          Option B               Option C
                                  │ enriched lockbox  payment advice /       released posting
                                  │ file → FLB2       statement post-proc.   and clearing APIs
                                  ▼   └────────┬──────────┴──────────────────────┘
                            SAP documents ◄────┘  (AUTO_POST directly; SUGGEST after analyst approval)
```

Run SAP's standard matching first. The agent works only on what standard processing left behind,
which keeps volume, risk and cost low and keeps SAP the system of record.

## What the agent reads

| Data | Typical S/4HANA source | ECC equivalent | Notes |
|---|---|---|---|
| Open customer items | ACDOCA / BSID compatibility view; operational journal entry item APIs | BSID | Read-only. Include ZUONR/assignment and reference fields the customer quotes. |
| Cleared items (duplicates) | ACDOCA / BSAD view | BSAD | |
| Customer and bank master | Business Partner (customer role, bank details) | KNA1, KNBK | Read-only. Changes go through MDG or a change workflow. |
| Corporate group, payer partners | KNA1-KONZS, KNVP partner functions | same | |
| Tolerance groups, reason codes | OBA3 / OBXL-style tolerances, OBBE reason codes | same | The agent's write-off limit must not exceed SAP's. |
| Lockbox and statement post-processing queue | FLBP / FEBAN items not cleared | same | The agent's worklist. |

Export these as a snapshot per run (as `data/sap/*.csv` does here) or read them through released
read APIs. Either way the agent needs a technical user with **display authorizations only**.

## Option A: enriched lockbox file through FLB2

The service already writes this file: `runtime/outbound/enriched_lockbox_<date>.lbx` (see
`lockbox_service/engine.py`). Each posted receipt is re-emitted in lockbox layout with the invoice
numbers, amounts, deductions and reason codes the agent decided.

- **How it posts:** SAP's lockbox import (FLB2, program RFEBLB00 in classic releases) reads the
  file and clears the invoices with its own logic. Items it still can't clear go to lockbox
  post-processing (FLBP).
- **Why it's attractive:** this is how many third-party cash application tools hand results back.
  It needs no custom posting code, and the lockbox program's controls and logs stay in place.
- **What to verify:** the lockbox format variant (BAI, BAI2 or a bank-specific layout), the
  invoice-number check algorithm configured for the lockbox, how deductions and reason codes
  are carried, the destination/origin and lockbox number, and how the file avoids double-posting
  checks the bank file already delivered (for example, a separate "agent" lockbox number).

## Option B: payment advices and bank statement post-processing

For ACH and wires the money arrives on the bank statement, not a lockbox file.

- **Payment advice route:** the agent's decision becomes a payment advice (header and line items:
  customer, invoices, amounts, deductions) that SAP uses to clear the statement item. Advices can be
  created manually (FBE1), by IDoc (REMADV / PEXR2002 in many systems) or by API where released.
  When the bank statement is (re)processed, SAP finds the advice by reference and clears. The mock
  SAP in this project models exactly this: `create_payment_advice` and `apply_advice`.
- **Statement post-processing route:** the bank statement is imported as usual (FF_5 or the
  Manage Bank Statements app). Unmatched items sit in post-processing (FEBAN, or the Reprocess
  Bank Statement Items app). The agent's proposal is shown to the analyst, who applies it there;
  over time, repeated patterns can become search strings or reprocessing rules that SAP applies
  itself.
- **What to verify:** the external transaction code and posting rule mapping for 115/165/195 (or
  the camt equivalents), the interpretation algorithms in use, whether payment advices are enabled
  for the statement's posting area, and how SUGGEST items are approved before the advice is created.

## Option C: released journal entry and clearing APIs

For clean-core or public-cloud landscapes, a side-by-side service (for example on SAP BTP) can
call released APIs to post incoming payments and clear open items.

- **Candidates to evaluate on the SAP Business Accelerator Hub:** the journal entry posting
  services (for example the asynchronous *Journal Entry – Post* SOAP service) and the journal
  entry clearing services (*Journal Entry – Clear* or bulk clearing), plus read APIs for
  operational journal entry items and business partners. Names and availability differ between
  S/4HANA Cloud Public Edition, Private Edition and on-premise releases.
- **ECC and older releases:** BAPIs and IDocs (for example FINSTA for statements, REMADV for
  advices, LOCKBX for lockbox data) or a customer-owned RFC that wraps clearing. Prefer released
  interfaces; document any unreleased function module as a risk.
- **What to verify:** that the API supports clearing customer items against the incoming
  payment with residuals, partial payments and reason codes in the customer's release; the
  communication arrangement and authorizations; idempotency (each decision carries a unique
  reference so a retry can't post twice); and error handling back to the worklist.

## Choosing an option

| Situation | Start with |
|---|---|
| Customer already uses SAP lockbox for checks | **A** for lockbox items |
| ACH and wire volume through bank statements | **B** (payment advices) |
| Public cloud, clean-core policy, or a BTP-based side-by-side app | **C**, after checking API coverage |
| First rollout, shadow mode | None: run the agent read-only, compare its proposals with what analysts post in FLBP/FEBAN, and measure before any write path is switched on |

Most deployments combine A and B. Whatever the option, keep these the same:

1. **AUTO_POST** goes straight to the chosen route; **SUGGEST** goes only after an analyst approves.
2. **POST_ON_ACCOUNT** posts on account to the identified customer and the item is re-evaluated
   when a remittance arrives.
3. **EXCEPTION** posts nothing. Reconciliation breaks stay in lockbox or bank clearing.
4. **Requests** (disputes, master-data changes, security reviews, alias proposals, bank inquiries)
   go to their owning teams' workflows (for example Dispute Management and MDG), never directly
   into master data.
5. The **evidence record** for every decision is stored next to the SAP document number, so an
   auditor can trace any posting back to the files and signals behind it.

## Other related SAP capabilities

Where a customer licenses SAP Cash Application or SAP's AI-based receivables features, treat their
match proposals as **one more signal** in the agent's cascade, inside the same controls, rather than
a second, competing matcher. See [architecture.md](architecture.md), section 8.
