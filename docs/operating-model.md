# Operating Model

A packaged product comes with a vendor who runs it. A built agent needs the same jobs covered by named owners, or it stays a prototype.

## Who owns what

| Area | Owner | What they do |
|---|---|---|
| Decision policy and thresholds | AR lead (business) | Approves threshold changes, value caps, tolerance use |
| Agent rules, parsers and adapters | Finance IT / SAP AMS team | Maintains BAI2, lockbox, 820 parsers and remittance adapters; releases changes |
| Calibration and monitoring | Finance IT with AR lead | Weekly calibration run; reviews the monitoring dashboard |
| Daily queue | AR analysts | Work SUGGEST and EXCEPTION items; their decisions are the training labels |
| Aliases | AR lead | Approves alias proposals; quarterly review of third-party aliases |
| Master data requests | Master-data team | Approves or rejects KNBK and KNA1 change requests |
| Bank relationships | Treasury | Bank file specs, format change notices, reconciliation-break inquiries |
| Audit | Internal audit | Reads evidence records; samples auto-posts each quarter |

## Change handling

- **Bank format change:** the bank gives notice; IT updates the parser in a test system and replays the last 30 days of files; any change in outcomes is reviewed before go-live.
- **New remittance source** (a customer's portal, a new payment service): a new adapter goes through the same replay test, plus a two-week shadow period for that source.
- **Threshold change:** proposed with the last 90 days of evidence (what would have changed), approved by the AR lead, logged.
- **Model or prompt change** (the LLM assist step): replayed against the scenario pack and a sample of recent items; must not change any decision whose deciding evidence was deterministic.

## Measurement

1. **Baseline before build:** monthly FLBP/FEBAN volume by gap type (G1–G13), unapplied and on-account cash by age, analyst hours.
2. **Shadow phase:** agent decisions compared with analyst decisions on the same items. This is the first real measure of accuracy.
3. **Ongoing:** straight-through rate by channel and customer, reversal rate of auto-posts (proposed target under 0.2%), override rate on suggestions, alias changes per week, drift in which pipeline step resolves the volume.

## Support

- Business hours support from the AR team for the queue; IT on call during lockbox and statement import windows.
- If the agent is down, standard SAP processing continues unchanged and items wait in FLBP/FEBAN as they do today. That's the fallback, and it's why the agent works on the queue rather than in front of FLB2.
