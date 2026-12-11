# Gap Analysis: Why Lockbox Cash Doesn't Match Itself

## 1. Three data streams, not one

| Stream | Who sends it | What it's for | What it contains |
|---|---|---|---|
| **BAI2 bank statement** (record types 01/02/03/16/88/49/98/99) | Bank | Cash reporting: balances and transactions per account | One line per credit. For lockbox it's usually **one total per deposit**. For ACH it has the originator name, company ID, trace and sometimes one addenda line. For wires it has the originator, bank and free-text OBI. |
| **Lockbox detail transmission** (BAI lockbox format, record types 1/2/5/6/4/7/8/9) | Bank (lockbox operations) | Check-level detail that SAP's FLB2 reads | For each check: amount, MICR routing/account, check number, remitter name (truncated) and invoice numbers keyed from the stub. |
| **Customer remittance advice** | Customer | Says which invoices the money is for | EDI 820, CTX addenda, emailed PDF/Excel, portal download, or a paper stub. It often arrives **separately and late**. |

> A common mistake: BAI2 and the lockbox file are often treated as the same thing. They aren't. Also, transaction codes 475 (Check Paid) and 495 (Outgoing Money Transfer) are **debits**. Incoming money uses **115** (Lockbox Deposit), **165/169** (ACH credit) and **195** (Incoming wire).

## 2. What each party has, and what it loses

```
Customer AP system                Bank                          Our SAP
-----------------                 ----                          -------
Legal entity + store/DC   --->   Remitter name, cut to   --->   KNA1-NAME1 "Tri-County Farm Supply Cooperative"
Invoice list w/ amounts   --->   0-n invoice nos (keyed) --->   BSID-XBLNR
Deductions + reasons      --->   (usually lost)          --->   Reason codes / disputes
Paying bank account       --->   MICR / ORG ACCT         --->   KNBK (may be outdated)
Payment ref / trace       --->   Trace, IMAD, cust ref   --->   (not stored on invoice)
```

## 3. The gaps

| # | Gap | Example in pack | Typical legacy outcome |
|---|---|---|---|
| G1 | **Name noise.** Store, DC, DBA or legal-entity names instead of the master name | S01, S13 | No customer → unapplied |
| G2 | **Truncation and OCR errors.** 34-char remitter field; keying errors (I/L, 0/O) | S01, S13 | No customer |
| G3 | **Unregistered bank account.** New treasury account or a payment provider | S04, S13 | MICR lookup fails at step 1 |
| G4 | **Decoupled remittance.** Cash today, invoice list by email, EDI or a supplier portal separately, sometimes days later | S02, S11, S15 | Unapplied until someone finds the email or logs in to the portal |
| G5 | **Deductions and short-pays.** Amount ≠ invoice | S03 | Manual clearing |
| G6 | **Bank fees.** Intermediary bank takes a fee from a cross-border wire | S08 | Small open residual |
| G7 | **Multi-customer payments.** One check for invoices of related legal entities | S05 | Part goes on account |
| G8 | **Third-party payers.** Payment service or factor pays for the customer | S10 | Unidentified |
| G9 | **Ambiguity.** Several customers or invoice combinations fit | S06, S09, S11 | Wrong auto-match, or unapplied |
| G10 | **Duplicates and misdirected payments** | S07, S14 | Silently unapplied |
| G11 | **Currency differences.** Foreign-currency invoice paid in USD at the bank's rate | S16 | Payment difference above tolerance, manual clearing |
| G12 | **No remittance at all.** Check with no stub, ACH with no addenda | S17 | Posted on account by MICR, never applied |
| G13 | **Bank file breaks.** Deposit and lockbox detail file disagree | S18 | Difference sits in lockbox clearing until month end |
| G14 | **Untrusted remittances.** Lookalike sender domains, requests to redirect refunds or change bank details | S19 | Applied from the email without checking the sender |
| G15 | **Incomplete remittances.** A page or line is lost in extraction, so the lines don't add up to the payment | S20 | Part of the cash left unapplied without explanation |
| G16 | **Structured data lost in BAI2.** ISO 20022 wires carry structured invoice data that a BAI2-only import never sees | S21 | Wire unapplied although the payer sent the invoice number |

## 4. The key insight

Most of the time, **the invoice number identifies the customer.** It's a stronger key than the name. Name matching (the focus of the original concept) is the fallback, not the main method. The engine should try the strong keys first:

1. Invoice / document reference → open item → customer
2. Bank account (MICR, ORG ACCT, BPR) → KNBK → customer
3. Payment reference join → remittance document → invoices
4. Alias table → customer
5. Fuzzy and similarity matching + amount
6. LLM reasoning, only for what's left and for explanations

See [architecture.md](architecture.md).
