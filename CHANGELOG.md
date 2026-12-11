# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-11

First public release: a reference implementation on synthetic data, not production-certified.

### Added
- **Decision engine** (`agent/`): answers *who paid* and *what for* with two separate confidence
  scores, then chooses AUTO_POST, SUGGEST, POST_ON_ACCOUNT or EXCEPTION.
- **Parsers** for BAI2 statements, BAI lockbox transmissions, ISO 20022 camt.054, EDI 820,
  remittance emails and a supplier-portal export.
- **Tool and permission layer**: read tools and proposal tools only. There is no tool to change
  bank details or customer master data, write off a deduction, or post a document.
- **Service and control room** (`lockbox_service/`): four inbound interfaces, a mock SAP with
  state and standard matching, a simulated clock, an analyst worklist, an enriched lockbox
  outbound file and an audit log.
- **Test pack**: fictional company Ridgeline Farms, SAP extracts, bank files and 21 scenarios
  covering the 16 documented gaps, plus a generator that rebuilds them.
- **Evaluation**: `python -m agent --eval` (22 outcomes across 21 scenarios) and
  `python -m lockbox_service --simulate`.
- **Optional language-model step**, off by default, behind a small adapter interface
  (`agent/llm.py`). Model-extracted remittance lines can never auto-post.
- **Tests** for parsers, the matching cascade, the controls, the model hook, the scenarios and the service.
- **Docs**: gap analysis, architecture, controls, operating model, file formats, SAP integration
  design notes and language-model guide.
- Packaging (`pyproject.toml`, console scripts `lockbox-agent` and `lockbox-service`), CI,
  Apache-2.0 license and citation metadata.

[0.1.0]: https://github.com/jyotinarang-hue/lockbox-cash-application/releases/tag/v0.1.0
