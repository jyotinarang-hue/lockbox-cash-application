# Security policy

## Scope

This project is a reference implementation that runs on synthetic data. It is **not
production-certified** and has no authentication: the control room is a single-user service
meant for `localhost`. Do not expose it to a network or point it at real bank files or SAP
systems without your own security review.

Reports are still welcome, especially about:

- ways to make the agent act outside its permission layer (for example change bank details,
  post without passing the decision policy, or treat an untrusted remittance as evidence);
- parser weaknesses with crafted bank or remittance files;
- path traversal or injection in the local service;
- anything in the design that would weaken a control described in [docs/controls.md](docs/controls.md).

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private vulnerability reporting
("Report a vulnerability" under the repository's **Security** tab). Include the version or
commit, the steps to reproduce and the impact you expect.

You can expect an acknowledgement within 7 days. Fixes are released as a new patch version and
noted in `CHANGELOG.md`.

## Supported versions

Only the latest release receives fixes.
