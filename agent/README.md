# Cash application agent

A working agent that reads the test pack (bank files, remittances and SAP extracts) and, for every receipt standard lockbox couldn't clear, decides **who paid** and **what for**, picks one of four outcomes and explains why in plain language.

It needs only Python 3.10 or later, with no packages to install and no API key. Run it from the project folder (or install it with `pip install -e .` and use `lockbox-agent`).

```
python -m agent                      # the morning worklist: 21 receipts, 11 / 5 / 2 / 3
python -m agent --explain S11        # how one decision was made: files, tool calls, evidence, explanation
python -m agent --as-of 2026-12-11   # re-run after Harbor Grill's late remittance arrives
python -m agent --eval               # score against scenarios/scenarios.json (22/22)
python -m agent --guardrails         # ask it to change a customer's bank details, and watch it refuse
```

Decisions and proposals are saved to `out/agent/`.

## How it's built

| File | What it does |
|---|---|
| `sources.py` | Reads the files: BAI2, BAI lockbox, EDI 820, camt.054, remittance emails, the portal export and the SAP extracts. It only reads. |
| `llm.py` | The optional language-model adapter interface. Off by default; see `docs/language-models.md`. |
| `tools.py` | The agent's tools and the permission layer. **Read tools** look things up in SAP data. **Proposal tools** write requests to an outbox for a person to approve. Any other tool name raises `PermissionDenied`. |
| `agent.py` | The decision loop: join the remittance, score who paid, work out what for, choose the outcome, raise follow-ups and explain. |
| `__main__.py` | Command line, worklist, `--explain`, `--eval` and `--guardrails`. |

**For each receipt the agent:**
1. **Finds the remittance** by trace number, payment reference or bank reference, or by amount and date as a last resort. It checks the sender against registered senders. An email from an unregistered or lookalike domain, or one that asks to change bank details, is ignored and goes to a security review.
2. **Scores who paid.** Each piece of evidence has a weight:
   - invoice on a trusted document 0.95
   - registered bank account 0.90
   - ACH company ID seen before 0.90
   - approved alias or name 0.70
   - registered sender 0.70
   - past payer text 0.50
   - amount equals open items 0.50

   The weights are combined as independent signals. Two candidates within 0.15 of each other is a tie.
3. **Works out what for** from the remittance lines and handles:
   - credit memos, partial payments and inferred missing lines
   - deductions mapped to SAP reason codes, which become dispute cases
   - bank fees within tolerance
   - exchange-rate differences

   When there is no remittance, it accepts an amount match only if exactly one set of open items fits.
4. **Chooses the outcome.** This table spells out step 4's rule:

   | Who paid | What for | Outcome |
   |---|---|---|
   | 0.97 or more | 0.95 or more | Auto-post |
   | 0.97 or more | below 0.80 | Post on account |
   | 0.80 or more (any other case) | 0.80 or more | Suggest |
   | below 0.80, or a tie | | Exception |
5. **Raises follow-ups** only through proposal tools: dispute case, master-data change request, security review, alias proposal, bank inquiry, watchlist.

**What it can never do:** there is no tool to change customer bank details (KNBK), change customer master data, write off a deduction or post a document. SAP posts from the agent's decision, under SAP's own controls. A missing tool can't be talked around, which an instruction in a prompt can be.

## Honest limits

- **Rules, not an LLM.** The decisions come from evidence rules and weights, with no language model involved. That's deliberate for the parts that move money. An LLM fits at two edges: reading messy PDFs and emails into remittance lines (here, simple parsers do it), and answering an analyst's questions about a decision. In both cases the output is checked against SAP data before it counts as evidence. Both hooks exist in `llm.py`, switched off by default: model-extracted lines can never auto-post, and a model-written narrative never changes a decision. See `docs/language-models.md`.
- **Hand-set weights and thresholds.** These are design values, not trained on real payment history.
- **The test pack is synthetic.** The eval proves the agent handles these 21 patterns, not that it's ready for a real bank file.
- **Each receipt is judged on its own.** The agent doesn't yet reserve invoices one receipt has already used when it looks at the next.
