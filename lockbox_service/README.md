# Lockbox service and control room

The cash application agent running the way it would in production. Files come in through interfaces at the times banks and customers actually send them, SAP's standard matching goes first, and the agent works the leftovers. The agent re-runs whenever a new remittance arrives, and people approve from a worklist. Every step is written to an audit log.

It needs only Python 3.10 or later, with no packages and no API key. Run it from the project folder (or use `lockbox-service` after `pip install -e .`):

```
python -m lockbox_service              # opens the control room at http://localhost:8765
python -m lockbox_service --simulate   # plays the whole day without a browser and checks the outcomes (22/22)
```

## What you can do in the control room

- **Next delivery** moves the clock to the next scheduled file and delivers it.
- **Play the day** delivers every file in order, at fast, normal or slow speed.
- **Go to time** moves the clock forward. Scheduled files on the way arrive at their own times. The clock never goes backwards; use **Reset** to start the day again.
- **Push now** delivers one file at the current clock time, even early. For example, push Harbor Grill's email on Tuesday instead of Friday.
- **Upload a file**, or drag one onto an interface card, to send your own file. You can also copy a file into an interface folder in Explorer, such as `runtime/interfaces/mailbox/inbound/`; the service picks it up within two seconds.
- **Click any receipt or activity line** to see what the agent decided:
  - the explanation
  - both scores against their thresholds
  - the invoices and the evidence
  - its journey from file to SAP document
  - the raw bank lines
  - every tool call
- **Approve, reject or mark as handled** from the receipt's panel.
- **Send requests on, or dismiss them** in the Requests tab. Requests are disputes, master-data changes, security reviews, alias proposals and bank inquiries.

## The day plan

Times are company time (US Central). Dates are 8 Dec 2026 unless noted.

| Time | Interface | File | What happens |
|---|---|---|---|
| 04:10 | EDI 820 | Northfield Markets 820 | Stored in the remittance inbox |
| 04:20 | EDI 820 | Apex 820 paying for Harbor Grill | Stored |
| 05:30 | Bank | Lockbox 0007742 (simulation only) | 6 clean cheques: **SAP standard clears all 6** |
| 05:45 | Bank | Lockbox 0007741 | 6 cheques. SAP clears none; the agent works them. |
| 06:14 | Bank | BAI2 account 2 (simulation only) | Lockbox 0007742 deposit reconciles; 1 clean ACH cleared by SAP |
| 06:15 | Bank | BAI2 main statement | 14 ACH and wires go to the agent. Lockbox 0007741 is 2,875.00 short (S18). |
| 06:20 | Bank | camt.054 | Shenandoah Grain & Feed wire remittance: the agent re-runs and posts S21 |
| 09:21–10:05 | Mailbox | Valley Foods, Bayside Grocers (quotes PO numbers), the lookalike Northfield email, Keystone Foodservice | Re-runs: Bayside and Keystone post; the lookalike email is caught |
| 11:30 | Portals | Valley Fresh Markets export | Re-run: S15 posts |
| Fri 11 Dec 07:17 | Mailbox | Harbor Grill email, 3 days late | Re-run: Harbor Grill's $56,000 moves from on account to the right two invoices |

The two "simulation only" files hold clean payments the test pack doesn't include. They exist so you can see SAP clear the easy ones first; the agent never touches them. They are written to `runtime/sim-files/` and their invoices exist only in the mock SAP. Nothing in `data/` changes.

## How it's built

| File | Role | In production |
|---|---|---|
| `interfaces.py` | Four inbound folders: bank, EDI, mailbox, portals. Also the day plan. | Filled by the bank SFTP job or SAP Multi-Bank Connectivity, the EDI translator, a Microsoft Graph or IMAP reader on the shared mailbox, and portal download jobs |
| `engine.py` | Picks up files and ignores duplicates (by content hash). It sends bank files to SAP and remittances to the remittance inbox, runs the agent on leftovers, re-runs open items when a remittance arrives, reserves invoices one receipt has claimed so another can't take them, and keeps the worklist, requests and audit log. | Same, as a service with a database and a queue |
| Enriched lockbox file (in `engine.py`) | After every posting, writes `runtime/outbound/enriched_lockbox_<date>.lbx`: each posted receipt with the invoices it pays, deductions and reason codes, in lockbox layout. You can see it in the SAP documents tab. | The second way to hand decisions to SAP: a file SAP's standard lockbox program (FLB2) posts, which is how third-party cash application tools often return results. Its layout must match the lockbox format and invoice-number algorithm configured in that SAP system. |
| `sap.py` | A mock SAP that keeps state: open and cleared items, standard lockbox and bank statement matching, payment advices, on-account postings and documents. | An adapter over S/4HANA OData APIs or ECC RFC and IDocs. The agent's decision becomes a **payment advice** that SAP clears with its own checks. |
| `server.py`, `static/control.html` | Local web server and the control room page | The analyst's worklist, without the clock and push buttons |
| `seed.py` | Writes the clean simulation-only files | Not needed |
| `../agent/` | The decision engine: unchanged rules, weights, tools and permission layer | Same |

**What the agent can't do here either:** it reads a snapshot of SAP and returns a decision. The engine turns an auto-post into a payment advice, and SAP posts it. Everything else is a request for a person. There is still no tool to change bank details or master data.

## Runtime folder

`runtime/` is created on start and emptied on Reset:

| Path | Contents |
|---|---|
| `runtime/interfaces/<name>/inbound/` | Drop files here |
| `runtime/interfaces/<name>/processed/` | Every file received, prefixed with its arrival time |
| `runtime/audit.jsonl` | One line per event: time, actor, what happened |

## Honest limits

- **The clock is simulated and the interfaces are folders.** The file formats are the real ones, but nothing connects to a bank, a mailbox or SAP yet.
- **The mock SAP is simplified.** Standard matching uses three rules: a MICR account registered to the customer, the payer name, and exact invoice amounts. Postings are records, not accounting entries.
- **State lives in memory.** Restarting the service starts the day again; the audit log file is kept until Reset.
- **Approving a request** only marks it as sent to the owning team.
- **It's a single-user local service**, with no login.
