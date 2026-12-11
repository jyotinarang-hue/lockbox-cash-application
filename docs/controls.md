# Controls & Guardrails

Cash application is a SOX-relevant process. The agent has to make audits easier, not harder.

## Hard rules (enforced in code, not in the prompt)

1. **No master-data writes.** The agent can't change KNBK, KNA1, payment terms or dunning data. It can only raise change requests that a separate team approves (S04).
2. **No automatic write-off of deductions.** Customer deductions (damaged goods, pricing, short-ship) always become dispute cases (S03). Only bank charges and small differences within tolerance groups (`data/sap/tolerance_groups.csv`) can be written off automatically (S08).
3. **No guessing on ties.** If two candidates are within 0.15 of each other, or two invoice combinations fit equally, the action is EXCEPTION or POST_ON_ACCOUNT, never AUTO_POST (S06, S09, S11).
4. **The LLM is never the sole evidence.** An LLM step can extract, explain or summarize. A decision needs at least one non-LLM signal.
5. **Third-party payers never identify a customer on their own** (S10).
6. **Value caps.** Auto-posting is limited per payment and per day. Above the cap, the action becomes SUGGEST.
7. **Duplicates are flagged, never auto-refunded** (S07).
8. **Amount alone never auto-posts an application.** When the only link to an invoice is the amount, application confidence is capped below the auto-post threshold (S17).
9. **Exchange-rate differences above tolerance need approval** (S16).
10. **Reconciliation breaks are never assigned to a customer.** A gap between the bank deposit and its detail file stays in clearing and goes to a bank inquiry (S18).
11. **Learned signals can't decide alone.** Payment-history patterns and SAP Cash Application proposals add confidence but can't auto-post without a deterministic key.
12. **Remittances must come from a registered sender.** Email remittances count as evidence only from domains in `data/sap/remittance_senders.csv`. Anything else, including lookalike domains, is excluded and logged (S19).
13. **Bank-detail and refund requests always go to security review.** A remittance that asks to change bank details or redirect a refund is never acted on by the agent or the analyst queue (S19).
14. **The remittance must add up.** If remittance lines minus discounts and deductions don't equal the payment, the item can't auto-post (S20).
15. **Thresholds change only with approval.** A nightly replay of analyst decisions recommends threshold changes. The AR lead approves them within bands that finance controls set; nothing is applied automatically.
16. **Repeat payments never approve a bank account.** Several payments from a new account can pre-fill a change request, but the master-data team still approves it.

## Segregation of duties

| Role | Can do |
|---|---|
| Agent | Read data, draft proposals, auto-post within policy, raise requests |
| AR analyst | Approve SUGGEST items, resolve exceptions, propose aliases |
| AR lead | Approve aliases above the dollar threshold, approve threshold changes within approved bands |
| Finance controls | Set the threshold bands, value caps and write-off limits; review the quarterly control report |
| Treasury / security | Review bank-detail and refund requests flagged by the agent |
| Master-data team | Approve KNBK/KNA1 change requests |
| Internal audit | Read-only access to evidence records |

## Monitoring

- Straight-through processing (STP) rate, by channel and customer
- **Reversal rate of auto-posts** (target < 0.2%)
- Override rate on SUGGEST items (high = thresholds too low or signals miscalibrated)
- Age of unapplied cash and on-account balances
- Alias table changes per week (a spike may mean poisoning or a process problem)
- Drift: share of payments resolved by each pipeline step

## Data protection

- Bank account numbers are masked in the UI except the last 4 digits
- Remittance emails are kept as long as AR document retention requires
- Prompts sent to the LLM contain only the fields needed (no full bank account numbers)
