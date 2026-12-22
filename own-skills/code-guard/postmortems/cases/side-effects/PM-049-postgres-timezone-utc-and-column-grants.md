---
id: PM-049-postgres-timezone-utc-and-column-grants
domain: side-effects
severity: P0
scope: stack
stack_tags:
  - node-backend
status: active
cluster: db-contract
one_liner: "Inheriting non-UTC DB session timezone (e.g. UTC+8) silently shifts timestamps/expirations by 8 hours; ORM INSERT/JOIN queries fail with 42501 under restricted DB roles when column grants omit DEFAULT or optional-module columns; and migration checks break on post-merge ordering."
file_globs:
  - "**/*prisma*"
  - "**/*migration*"
  - "**/*grant*"
  - "**/*db*"
  - "**/*pool*"
diff_patterns:
  - "PrismaClient|createPool|SET TIME ZONE|42501|PRAGMA database_list|migration"
keywords:
  - "PostgreSQL"
  - "Prisma"
  - "timezone"
  - "UTC"
  - "UTC+8"
  - "8 hours"
  - "column grant"
  - "42501"
  - "restricted role"
  - "migration order"
  - "SQLite"
  - "PRAGMA database_list"
  - "时区"
  - "列级权限"
l1_check: "Integration tests using non-UTC test DB + independent client timestamp check, real restricted DB role (not superuser), and migration ID/checksum verification"
created_at: "2026-12-22"
---

# PM-049 · DB Session Timezone 8h Drift, Restricted-Role Column Grants (42501) & Migration Checks

- **Severity**: P0 | **Domain**: `side-effects` | **Scope**: `stack` (`node-backend`, `postgres`, `prisma`, `sqlite`)
- **Trigger**: When PostgreSQL defaults to `UTC+8`, API writes a 5-minute TTL that a background worker reads as 8h05m (or timestamps shift 8h earlier); installing only base modules hits HTTP 500 / `42501` because column `SELECT`/`INSERT` grants miss a joined column or an ORM-emitted column with a DB `DEFAULT`; branch merge triggers false migration-history mismatch; or switching startup command silently opens a different SQLite file.
- **Root Cause**:
  1. Read/write DB pools inherit the server's default session timezone while app/ORM interprets values as UTC—masked whenever test DBs default to UTC or the same adapter writes and reads back.
  2. Integration tests run as a superuser/full-module role, hiding missing column-level `SELECT` (in base queries) and `INSERT` (for columns with `DEFAULT` still explicitly listed by Prisma/ORM).
  3. Startup migration verifier compares positional array order rather than ID + content checksum + dependencies.
- **Fix Pattern**:
  1. Explicitly configure `UTC` on every read and write pool connection without mutating global DB settings; keep test DB default non-UTC and verify timestamps with an independent client.
  2. Audit actual ORM-generated `INSERT`/`SELECT` column lists against minimal role grants; run permission integration tests with the real restricted role (verifying own-read, no cross-user read, no unauthorized write).
  3. Validate migrations by ID, checksum, and dependency graph (still blocking missing or tampered migrations); verify active SQLite file via `PRAGMA database_list` before initializing.
- **Automated Gate**: Restricted-role DB integration test + non-UTC DB cross-process TTL assertion (`300s` exact) + 4-case migration check test.
