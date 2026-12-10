# Schema Migrations

Numbered Cypher migration files for all schema changes.

## Rules
1. Number sequentially: `001_initial.cypher`, `002_add_x.cypher`
2. Use `MERGE` and `IF NOT EXISTS` — migrations are idempotent
3. Never modify after running on production
4. New node labels or edge types require a GitHub issue and Rey approval first

## Status after migration 013 (DESIGN.md G9, issue 218)
Migrations 001 to 013 are the record of how the live graph was built up to the claim-structure rework. They are frozen and
nothing replays them: the graph is now built from the seeds and `claims/accepted/*.json` by `scripts/build_graph.py`, which
replaces the whole graph content on every run, so there is no migration 014 for the Part B change. Several of these files
MATCH nodes by name or symbol, which the CURIE-keyed seeds no longer carry, so running them against a built graph would do
the wrong thing. Do not add numbered migrations for claim content: change the claim file or the builder and rebuild.
