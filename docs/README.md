# NKChain documentation

This folder contains operational and technical documentation for the current repository.

## Start here

- NKCHAIN_MANUAL.md — end-to-end explanation of backend architecture, ledger accounting, security, interactive CLI workflows, database lifecycle, tests and operations.
- architecture.md — current editable Mermaid diagrams covering system context, initial-administrator bootstrap, backend layers, transfer/idempotency lifecycle, administrator funding, ledger data model, authentication/session security, reversals/audit and the interactive CLI journey.
- database-migration-runbook.md — backup, rehearsal, upgrade, validation, legacy administrator provisioning and recovery.
- database-setup.txt — PostgreSQL environment configuration reminder.
- demo-runbook.md — repeatable UI-first walkthrough with administrator system funding, concurrency-test evidence and read-only PostgreSQL verification.
- interview-walkthrough.md — technical explanations and a structured engineering interview/project-showcase narrative.

## Repository-level references

- ../README.md — project overview and quick start.
- ../NKChain Directory and File Reference.txt — responsibilities and rationale for individual files.
- ../NKChain_Directory_Structure.txt — current tracked layout.
- ../Invariants.txt — rules that must remain true.
- ../File and Folder structure/ — text notes associated with architecture diagrams.

Older JPEGs in Diagram images/ are retained as historical references. The editable diagrams in architecture.md describe the current interactive-only architecture.


## Authentication additions

The authentication and recovery implementation is documented in the manual, architecture and demo runbook. Migration 20270101_0005 adds hashed recovery credentials, login-lockout state and password-reset requests; migration 20270101_0006 adds persistent IP rate-limit buckets; migration 20270101_0009 adds PostgreSQL-enforced ledger immutability and per-asset balancing. The new app/models/password_reset.py and app/models/rate_limit.py files own those persistence models. tests/test_password_recovery.py covers phrase verification, approval, one-time token delivery, request limits and login lockout.


The ledger database-guard verification script runs against fresh and populated legacy databases in CI. It proves that transaction headers and ledger entries cannot be destructively mutated or truncated, and that deferred constraints reject incomplete or cross-asset-netted postings.
