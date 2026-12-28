# nf1-swarm Data Warehouse Design

## Architectural decision (settled)

**LadybugDB = claims only. SQLite = paper tracking only.**

LadybugDB stays strictly focused on the knowledge graph — Claims, entities, typed edges. No Paper nodes in LadybugDB.

Rationale: paper tracking is pipeline provenance, not scientific knowledge. Mixing it into the knowledge graph conflates two distinct concerns. SQLite is always available (no daemon dependency), zero-latency, grep-able from shell, and simple to maintain.

`claims/provenance.csv` is deprecated once the SQLite papers table is seeded — the PMID→claim relationship already lives in each claim JSON's `source_pmid` field and is queryable via `grep -l '"source_pmid": "32187457"' claims/accepted/*.json`.

## SQLite schema (`data/swarm.db`)

```sql
CREATE TABLE papers (
  pmid           TEXT PRIMARY KEY,
  doi            TEXT UNIQUE,
  title          TEXT,
  year           INTEGER,
  journal        TEXT,
  status         TEXT CHECK(status IN ('queued','in_progress','done','skipped')),
  source_type    TEXT CHECK(source_type IN ('primary','review','review_extraction')),
  issue_number   INTEGER,
  processed_date TEXT   -- ISO date
);
```

No `claims` table — claim deduplication is handled by LadybugDB natively via CURIE identity on entity nodes.

## Agent query interface

`scripts/lookup.py` — agents call this, never load the DB into context:

```bash
uv run python scripts/lookup.py --pmid 32187457
uv run python scripts/lookup.py --doi 10.1056/NEJMoa1912735
uv run python scripts/lookup.py --status queued
```

Output: small JSON object (`{"pmid": ..., "status": "done", "issue_number": 23}` or `{"found": false}`). Agents consume tens of bytes, not kilobytes. Run before opening any paper-queue issue.

## Sync strategy

- **`scripts/rebuild_db.py`**: full resync from open GitHub issues + `literature/processed.md`; `scripts/lookup.py` runs it when `data/swarm.db` is missing. No scheduled job runs it (the DB is untracked, so a runner's copy would be thrown away).
- **Agent incremental on commit**: Dirk inserts a `papers` row when fetching (status=queued), marks `done` on commit. `accept_claim()` / `reject_claim()` call a sync helper.

## reading_queue.json

Captures the primary papers that reviews cite, queued for reading so the review-sourced leads in `claims/pending/` can be fact-checked against them.

```json
{
  "source_pmid": "35788692",
  "target_pmid": "32187457",
  "claim_sketch": "Selumetinib produced partial responses in 70% of children with NF1-PN",
  "grounding_hints": {"subject_id": "CHEBI:90227", "predicate": "biolink:treats", "object_id": "MONDO:0003304"},
  "priority": 3,
  "status": "queued"
}
```

`status` cycles: `queued` → `assigned` → `extracted`. Graude populates when converting a review's cited-paper list to downstream paper-queue issues. Dirk checks this file (and the SQLite DB) before opening any paper-queue issue.

No scheduled job maintains `reading_queue.json`, and the file does not exist in the repo today.

## Implementation issues

- #62: SQLite lookup layer (data/swarm.db + scripts/lookup.py) — Emily, landed in main; PR #70 open for formal merge
- #65: `source_quote` field on claims schema — Emily, scientific governance (PR); PR #72 open
- #80: Tier 3 semantic validation (SRI Node Normalizer at Kim's write time) — Emily, queued
- #81: CI focused validation (changed claims only) — Emily, queued
- #82: Provenance integrity check (LadybugDB vs JSON diff, daily-health.yml) — Emily, queued

## Status dashboard

For displaying swarm state to Gregory, generate an HTML widget (`status_dashboard.html`) written to `$TMPDIR` and displayed with `::preview{file="..."}`. Include: accepted/pending/rejected claim counts as large numbers, recent completions, open PRs with scientific-governance vs fast-path labels, blockers, and next actions. This persists across the conversation and does not get lost like prose updates do.
