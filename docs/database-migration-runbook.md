# NKChain database migration runbook

This runbook covers schema upgrades for an existing PostgreSQL deployment.
Use it only with an operator authorized to back up, restore and migrate the
target database. Confirm the environment and maintenance window before
executing production commands.

## 1. Scope and safety rules

- Use PostgreSQL backups and Alembic migrations for schema changes.
- Never use Base.metadata.create_all() as a production upgrade mechanism.
- Take and validate a recoverable backup before changing the database.
- Rehearse the exact migration against a restored copy of the target database.
- Stop application writes during the migration and validation window.
- Do not run an Alembic downgrade as an automatic rollback.
- Keep database URLs, passwords, access tokens and backup keys out of source
  control, terminal transcripts and incident tickets.

The migration chain currently includes:

- 20261227_0001: migration-owned DDL for the five foundational tables, additive compatibility fields for supported legacy schemas, and the ledger append-only trigger.
- 20261227_0002: audit log and revoked-token tables.
- 20261227_0003: compatibility mapping from legacy is_admin to role.
- 20261228_0004: per-user token_version for session invalidation.
- 20270101_0005: hashed recovery phrases, login/recovery lockout state and password-reset requests.
- 20270101_0006: persistent PostgreSQL IP rate-limit buckets.
- 20270101_0007: persistent escalating authentication throttles.
- 20270101_0008: username-scoped throttle cleanup and trusted local operator audit attribution.
- 20270101_0009: transaction-header immutability, ledger TRUNCATE protection and deferred per-asset balancing enforcement.
- 20270101_0010: status/entry consistency, missing transaction-status check constraint, asset-specific debit/credit precision and a transaction_id lookup index. It widens the physical numeric columns to unconstrained NUMERIC without rewriting values so PostgreSQL can inspect input scale before coercion; its trigger preserves the previous NUMERIC(38,18) range and applies asset decimal_places.

Some downgrade functions intentionally retain security/audit data. Revision
20261227_0001 removes the ledger-entry append-only trigger, and 20270101_0009 removes transaction immutability, TRUNCATE and per-asset balancing controls on downgrade. A downgrade therefore weakens financial controls and is not a routine rollback.

## 2. Preflight checks

1. Identify the exact environment and database. Confirm hostname, database
   name and deployment release with a second operator.
2. Confirm the application release is compatible with the target Alembic head.
3. Confirm database health and sufficient disk space for backup and rehearsal.
4. Schedule a maintenance window. Stop API workers, background workers,
   scheduled jobs and other write-capable processes before the final backup.
5. Ensure the backup destination is encrypted and access-controlled.
6. Record the current migration revision:

   ~~~bash
   alembic current
   alembic heads
   ~~~

   If the database is not at the expected starting revision, stop and review
   migration history before proceeding.

7. Before applying revisions 20270101_0009 and 20270101_0010, confirm the
   historical ledger is internally consistent. Revision 0009 performs a
   read-only preflight for completed transactions without entries and
   per-asset imbalances. Revision 0010 additionally checks transaction status
   vocabulary, rejects historical PENDING/FAILED transactions with entries,
   and checks existing ledger values against each asset's decimal_places.
   It refuses to install the guards when reconciliation is required and
   reports sample IDs. Do not bypass these checks by disabling triggers or
   editing/deleting ledger history; investigate the affected records and use
   an approved, auditable remediation plan. Revision 0010 widens the debit and
   credit columns from NUMERIC(38,18) to unconstrained NUMERIC so a BEFORE
   INSERT trigger can inspect incoming fractional scale before typmod rounding.
   The trigger retains the old 20-integer/18-fractional capacity and enforces
   each asset's decimal_places. The ALTER COLUMN operation may rewrite and
   exclusively lock ledger_entries; estimate table size, disk headroom and
   maintenance duration during rehearsal before applying it to a large ledger.

## 3. Create and validate a pre-migration backup

Set DATABASE_URL through the deployment secret manager or a protected
operator shell. Do not paste its value into documentation or commit it.

   ~~~bash
   pg_dump --format=custom --no-owner --no-acl \
     --file=nkchain-pre-migration.dump "$DATABASE_URL"
   ~~~

Check that PostgreSQL can read the archive:

   ~~~bash
   pg_restore --list nkchain-pre-migration.dump
   ~~~

Record the backup timestamp, source environment, database name, file size and
a cryptographic checksum in the deployment record. Store the backup off-host
or in the approved encrypted backup system. Do not proceed if backup creation
or archive validation fails.

## 4. Rehearse on a restored copy

Perform this rehearsal before the production maintenance window. Use a new
isolated database with the same PostgreSQL major version and relevant
extensions as production.

Create the rehearsal database using the approved database administration
process, then restore:

   ~~~bash
   createdb nkchain_restore_rehearsal
   pg_restore --exit-on-error --no-owner --no-acl \
     --dbname=nkchain_restore_rehearsal nkchain-pre-migration.dump
   ~~~

Point DATABASE_URL at the rehearsal database and run:

   ~~~bash
   alembic current
   alembic upgrade head
   alembic current
   ~~~

Run application tests against a separate isolated test database. Do not let
test fixtures point at the restored rehearsal database if those fixtures drop
or recreate tables.

Validate at minimum:

- Existing user IDs and usernames remain present.
- Legacy administrator privileges are represented by role = ADMIN.
- The legacy administrator is explicitly provisioned with a new password and
  verified status using the trusted operator procedure below; do not assume
  role mapping alone grants a usable administrator session.
- Existing account IDs, ownership and system-account codes remain unchanged.
- Existing asset symbols and precision settings remain unchanged.
- Transaction references and statuses remain unchanged.
- Ledger entry IDs, transaction/account/asset references and debit/credit
  values remain unchanged.
- Sampled transactions remain balanced per asset.
- audit_logs and revoked_tokens and their expected indexes exist.
- password_hash, role, is_verified, token_version, reset_phrase_hash, failed_login_attempts, locked_until, recovery_phrase_failures and recovery_phrase_locked_until columns exist on users.
- password_reset_requests and rate_limit_buckets exist.
- request_hash and reversal_of_id columns and the unique reversal constraint
  exist on ledger_transactions.
- The ledger-entry append-only trigger rejects UPDATE and DELETE; transaction headers reject UPDATE and DELETE; both ledger tables reject TRUNCATE. Deferred database constraints reject completed transactions without entries, PENDING/FAILED transactions with entries, and any transaction whose entries do not balance independently by asset.
- PostgreSQL rejects debit or credit precision beyond the referenced asset's decimal_places and enforces the former NUMERIC(38,18) maximum range. The physical NUMERIC columns are widened to unconstrained NUMERIC solely so a BEFORE INSERT trigger can inspect fractional digits before PostgreSQL typmod rounding; existing stored values are not rewritten.
- `ix_ledger_entries_transaction_id` exists after both fresh installation and legacy upgrade.
- Authentication and representative authorized/unauthorized API operations
  behave as expected.

Record the rehearsal result and any differences from production. Do not proceed
until unexpected data changes or validation failures are resolved.

## 5. Production migration

At the approved maintenance window:

1. Confirm write-capable application processes are stopped or the service is
   in a verified read-only/maintenance state.
2. Create a fresh final backup using section 3.
3. Confirm the backup archive is readable and the target database is correct.
4. Apply the migration:

   ~~~bash
   alembic upgrade head
   ~~~

5. Confirm the database reached the expected head:

   ~~~bash
   alembic current
   alembic heads
   ~~~

Do not restart write traffic if Alembic reports an error or the database is not
at the expected head.

## 6. Post-migration validation and controlled restart

Repeat the data-preservation, balance, schema and trigger checks from section 4
against production. Use read-only queries where possible. Verify:

- User, account, asset, transaction and ledger-entry counts against the
  pre-migration deployment record.
- Sampled account balances computed from ledger entries, not cached values.
- Per-transaction/per-asset debit and credit totals.
- Admin/customer role mapping and authentication behavior.
- At least one intended legacy administrator has been provisioned, can log in,
  and can access a protected administrative endpoint.
- Token-version defaults and revoked-token persistence.
- Audit logging for a controlled administrative operation, if applicable.
- API health and a controlled low-risk read operation.

Only after validation succeeds should application processes be restarted and
write traffic restored. Monitor database errors, authentication failures,
transfer failures, latency and application logs after release.

## 7. Restore administrator access after legacy migration

The compatibility migration maps legacy `is_admin = TRUE` to
`role = ADMIN`, but deliberately does not mark those users verified or
assign passwords. Treat role mapping and credential provisioning as separate
operator-controlled steps.

After the restored-copy rehearsal (and again after production migration):

1. Identify the intended administrator account using the approved operator
   identity-verification procedure.
2. Configure `DATABASE_URL` and `JWT_SECRET_KEY` through the protected
   operator environment. Never put credentials in command arguments or logs.
3. Run the interactive provisioning utility from the application release:

   ~~~bash
   python -m scripts.provision_admin
   ~~~

4. Enter the existing administrator username and a new password when prompted.
   The utility sets the account role to `ADMIN`, marks it verified, hashes the
   password, and increments `token_version` to invalidate prior sessions.
5. Log in through the normal authentication flow and verify access to a
   protected administrative endpoint, such as the audit-log read endpoint.
6. Record the operator, account identifier, timestamp and verification result
   in the deployment record. Do not record the password or token.

Do not promote an account solely because its legacy flag is set without
confirming the account owner. Provision only the intended administrator
identities and retain the normal approval controls.

## 8. Recovery and incident handling

If migration or post-migration validation fails:

1. Keep write traffic stopped. Do not attempt ad hoc SQL changes to ledger
   entries or migration history.
2. Preserve application logs, PostgreSQL logs, the failed database and backup.
   Record the failing revision and error.
3. Notify the deployment owner and database operator.
4. Decide whether a forward-fix migration is safer than restoring the backup.
   A forward fix is generally preferable if valid writes occurred after
   migration and must be preserved.
5. If restoration is approved, restore the pre-migration backup into a new,
   isolated database first. Validate it before directing application traffic
   to it.
6. Coordinate application code rollback separately. An older release may not
   be compatible with a newer schema; reverting code does not imply that a
   schema downgrade is safe.
7. Record the recovery decision, data-loss window (if any), validation results
   and approvals.

Do not run alembic downgrade as the default recovery action. In particular,
the downgrade for 20261227_0001 removes the ledger append-only trigger, while
later revisions deliberately retain audit/session security structures.
Review every downgrade operation and its financial/security impact before any
explicitly approved use.

## 9. Completion record

Record the environment and database identifier (never credentials), application
release, Alembic revision before/after, backup timestamp and checksum, rehearsal
result, migration start/end times and operator, validation results, and any
incident, recovery action or follow-up work.
