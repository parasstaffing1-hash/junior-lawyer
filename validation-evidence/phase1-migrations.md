# Phase 1 — Real PostgreSQL migration chain

Campaign: production-hardening (master prompt, 2026-08-16)
Branch: `prod-hardening`

## Environment

- PostgreSQL **16.14**, compiled by Visual C++ build 1944, 64-bit
  (`select version()` on the local instance, port 55432, trust auth, ephemeral
  data dir at `/tmp/jl_pgdata` — no production data touched)
- Database: `jl_prod` (fresh, empty schema)
- Connection: `DATABASE_URL=postgresql://jl@localhost:55432/jl_prod`
- Driver: asyncpg 0.31.0; URL normalized through `app.db.url.prepare_database_url`

## Chain defect found and fixed (Postgres-only)

`alembic/versions/20260808_0009_law_firm_security.py` line 357 re-created
unique constraint `uq_legal_sources_code` on `legal_sources` — but migration
`0003` already declared that constraint in its `CREATE TABLE`. SQLite's
batch-table-recreate tolerated the duplicate; Postgres (constraint names are
schema-wide) failed with:

```
sqlalchemy.exc.ProgrammingError: relation "uq_legal_sources_code" already exists
[SQL: ALTER TABLE legal_sources ADD CONSTRAINT uq_legal_sources_code UNIQUE (code)]
```

The `create_unique_constraint` was pure cruft: the very next batch in 0009
drops the constraint and converts it to the ORM's unique-index representation.
Removed the redundant create and documented why in the migration. No other
create-without-drop duplicates exist in the chain (verified `uq_matters_reference_number`
and the playbook constraints are proper drop-then-create pairs).

## Commands run (gate evidence)

```bash
# from apps/api, with DATABASE_URL set to the local instance

python -m alembic upgrade head        # 0001 → 0050, clean
python -m alembic heads               # 20260818_0050 (head) — single head
python -m alembic current             # 20260818_0050 (head)
python -m alembic downgrade 20260815_0049   # 0050 → 0049, clean
python -m alembic current             # 20260815_0049
python -m alembic upgrade head        # 0049 → 0050, clean
python -m alembic current             # 20260818_0050 (head)
```

## Results

| Check | Result |
|---|---|
| Single head | `20260818_0050 (head)` ✓ |
| Upgrade 0001→0050 | clean ✓ |
| Downgrade 0050→0049 (round-trip) | clean ✓ |
| Upgrade 0049→0050 round-trip | clean ✓ |
| Applied revision | `20260818_0050` |
| Tables in `public` schema at head | 282 |
| Type widening in 0043 (`agent_recipe_key`) | applied cleanly ✓ |
| 22 new tables (medical, eDiscovery, filing, workflow, actions, judge) | created ✓ |

Gate status: **PASS** — alembic current shows one head on Postgres and a
round-trip down-and-up completes without error.
