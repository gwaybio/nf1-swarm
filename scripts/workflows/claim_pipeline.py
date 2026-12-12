"""Antigravity `run_workflow` script: hands-off multi-paper NF1 claim extraction pipeline.

Runs waves of `Dirk -> Otto -> [Archie] -> Rey` up to `max_papers` without bloating
any coordinator context window and WITHOUT touching the live Neo4j graph (Kim is
never invoked; live graph writes remain held per issue #180).

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/claim_pipeline.py",
        Description="Run NF1 claim pipeline (Dirk -> Otto -> [Archie] -> Rey)",
        Args={
            "max_papers": 3,              # smoke test: 3; unattended run: 100
            "concurrency": 3,             # parallel papers per wave (3-4 recommended)
            "oa_only": True,              # only dispatch PMC/ready OA papers
            "primary_only": False,        # set True to skip review/guideline issues
            "auto_queue_cited": True,     # dedup & open [DIRK] issues for newly cited primaries
            "max_new_issues_per_paper": 20,
            "include_archie": True,       # auto-verify flagged errata / quote disputes
            "issues": [],                 # optional explicit issue numbers, e.g. [192, 193, 194]
            "dry_run": False,             # True -> list ready queue without spawning agents
        },
    )
"""
import json
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")
QUEUE_CLI = REPO / "scripts" / "claim_pipeline_queue.py"

MAX_PAPERS = int(args.get("max_papers", 100))
CONCURRENCY = max(1, int(args.get("concurrency", 3)))
OA_ONLY = bool(args.get("oa_only", True))
PRIMARY_ONLY = bool(args.get("primary_only", False))
AUTO_QUEUE_CITED = bool(args.get("auto_queue_cited", True))
MAX_NEW_PER_PAPER = int(args.get("max_new_issues_per_paper", 20))
INCLUDE_ARCHIE = bool(args.get("include_archie", True))
EXPLICIT_ISSUES = [int(x) for x in args.get("issues", [])]
DRY_RUN = bool(args.get("dry_run", False))
LOG_RUN = bool(args.get("log_run", True))


def git_rev_parse(ref: str) -> str:
    res = subprocess.run(["git", "rev-parse", "--short", ref], cwd=REPO, capture_output=True, text=True, check=False)
    return res.stdout.strip() or "unknown"


RUN_ID = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
STARTED_AT = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)
START_SHA = git_rev_parse("origin/main")


def run_queue_cli(*cli_args: str) -> dict | list:
    cmd = ["uv", "run", "python", str(QUEUE_CLI), "--repo-root", str(REPO), *cli_args]
    res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


DIRK_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ok", "blocked", "skipped"]},
        "paper_scope": {"type": "string", "enum": ["core_germline_nf1", "somatic_or_peripheral", "off_topic"]},
        "issue_number": {"type": "integer"},
        "pmid": {"type": "string"},
        "commit_sha": {"type": "string"},
        "primary_pending_ids": {"type": "array", "items": {"type": "string"}},
        "secondary_pending_ids": {"type": "array", "items": {"type": "string"}},
        "cited_primary_pmids": {"type": "array", "items": {"type": "string"}},
        "needs_archie": {"type": "boolean"},
        "archie_reason": {"type": "string"},
        "summary": {"type": "string"},
    },
    "required": [
        "status", "paper_scope", "issue_number", "pmid", "commit_sha",
        "primary_pending_ids", "secondary_pending_ids",
        "cited_primary_pmids", "needs_archie", "archie_reason", "summary",
    ],
}


def filter_cited_pmids_for_scope(paper_scope: str | None, cited_pmids: list[str] | None) -> list[str]:
    """1-hop citation-drift circuit breaker: only core_germline_nf1 papers may expand the queue."""
    if paper_scope != "core_germline_nf1":
        return []
    return list(cited_pmids or [])

OTTO_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ok", "blocked", "skipped"]},
        "commit_sha": {"type": "string"},
        "grounded_ids": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["status", "commit_sha", "grounded_ids", "summary"],
}

ARCHIE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["supported", "contradicted", "blocked"]},
        "summary": {"type": "string"},
    },
    "required": ["status", "summary"],
}

REY_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ok", "blocked", "skipped"]},
        "commit_sha": {"type": "string"},
        "accepted_ids": {"type": "array", "items": {"type": "string"}},
        "rejected_ids": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["status", "commit_sha", "accepted_ids", "rejected_ids", "summary"],
}


async def process_one_paper(item: dict) -> dict:
    issue_num = item["issue_number"]
    pmid = item["pmid"]
    paper_type = item["paper_type"]
    title = item["title"]
    local_pdf = item.get("local_pdf")

    result = {
        "issue_number": issue_num,
        "pmid": pmid,
        "title": title,
        "paper_scope": None,
        "stages": {},
        "cited_primary_pmids": [],
        "final_status": "unknown",
    }

    try:
        # ── Stage 1: Dirk ──────────────────────────────────────────────────────
        dirk_wt = f"/home/gway/repos/nf1-swarm-dirk-i{issue_num}"
        dirk_branch = f"dirk/paper-{pmid}-i{issue_num}"
        dirk_prompt = f"""You are Dirk (nf1-swarm). Read AGENTS.md, .hermes/profiles/dirk/SOUL.md, and .hermes/agentic_harness/skills/role_skills/dirk/nf1-extract-claims/SKILL.md (plus references/guide.md and references/stage1-extraction-details.md).

Task: Process GitHub Issue #{issue_num} (PMID:{pmid}, paper_type={paper_type}):
Title: {title}

Steps:
1. Run `gh issue view {issue_num} --comments` to read full details.
2. Create an isolated worktree from origin/main:
   `scripts/new_worktree.sh dirk {dirk_branch} i{issue_num} --base origin/main`
   Work strictly inside `{dirk_wt}`. NEVER touch `{REPO}`.
3. Verify PMID:{pmid} is not already in `literature/processed.md` or `claims/`. Check PubMed XML for `ErratumIn`.
4. Fetch full text:
   {"- LOCAL PDF SUPPLIED (paywalled full text ready on disk): read `" + local_pdf + "` directly (never commit the PDF). First check `pdftotext '" + local_pdf + "' - | wc -c`: if >= 2000 chars use `uv run python literature/text_cleaner.py --input '" + local_pdf + "'` (or `pdftotext` without `-layout`); if < 2000 chars (image-only scan), run `uv run python literature/text_cleaner.py --input '" + local_pdf + "' --force-ocr` (or render pages via `pdftoppm` + `read_file`) AND set `needs_archie: true` with `archie_reason` noting scanned/OCR PDF so Archie verifies quotes and numbers against page images." if local_pdf else "- Fetch PMC XML / `literature/fetcher.py` (or check `" + str(REPO / "literature" / "paywalled_pdfs") + "` if a local PDF exists)."}
   Classify `paper_scope` per `SKILL.md` (`core_germline_nf1`, `somatic_or_peripheral`, or `off_topic`) and extract claims following FETA Stage 1 and DESIGN.md Part A:
   - `core_germline_nf1`: extract all falsifiable NF1 claims (primary papers: `semantic_triple: null`, `bel_notation: null`, `related_nodes: []`, verbatim `source_quote`, `source_date`, `curation_history` using `date +%F`; review/guideline papers: `source_tier: secondary`, `evidence_type: ECO:0000033`, strength <= 2, verified `cited_pmids`, plus any adopted consensus recommendations `ECO:0000034`, strength <= 2). Populate `cited_primary_pmids` (verified via PubMed) ONLY on `core_germline_nf1` papers for cited primary studies whose in-text context indicates germline NF1, germline NF1-overlap RASopathies/differential diagnosis, neurofibromin biology/signaling, or NF1 model systems.
   - `somatic_or_peripheral`: still extract genuine, falsifiable NF1-specific claims (explicitly stating the sporadic/somatic context in `claim_text`), ignore unrelated genes/findings, and return `cited_primary_pmids: []`.
   - `off_topic` (or peripheral papers with 0 NF1 claims): write 0 claim files, return `status: "skipped"` with empty ID/citation lists, skip steps 5–6, and run step 7 with `--record-claim-count 0 --record-claim-ids "0 claims — skipped (<paper_scope>)"` so PMID:{pmid} is recorded in `literature/processed.md` and the worktree is removed.
5. Validate:
   - `uv run python scientific-governance/claim-validation-harness/claim_validator.py`
   - `uv run python scientific-governance/claim-validation-harness/check_cited_pmids.py`
   - `uv run python scripts/check_claim_folders.py`
6. Commit ONLY your new claim files in `{dirk_wt}` (`claim(dirk): <short title> (PMID {pmid}, issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`). Do NOT edit `literature/processed.md` before step 7 (step 7 appends it after rebasing inside the push lock so parallel Dirk runs never conflict on `processed.md`).
7. Push safely, append to `literature/processed.md` atomically after rebase, and clean up the worktree using the serialized helper (NEVER force-push):
   `uv run python {QUEUE_CLI} push-worktree --worktree {dirk_wt} --remove --record-paper "<ShortCitation>" --record-pmid {pmid} --record-claim-count <N> --record-claim-ids <ids...> --record-date $(date +%F)`
8. Post `[Dirk] STATUS:` comment on issue #{issue_num} via `gh issue comment {issue_num} --body-file ...` (ZERO `@` handles anywhere), including `Scope: <paper_scope>`.

Do NOT ground entities, do NOT open a PR, do NOT close issue #{issue_num}, and do NOT open new GitHub issues yourself. Return the exact JSON via `finish`."""

        dirk_out = await agent(
            dirk_prompt,
            schema=DIRK_SCHEMA,
            role=f"Dirk #{issue_num} (PMID:{pmid})",
            workspace="inherit",
        )
        result["stages"]["dirk"] = dirk_out
        paper_scope = dirk_out.get("paper_scope")
        result["paper_scope"] = paper_scope
        raw_cited = dirk_out.get("cited_primary_pmids") or []
        result["cited_primary_pmids"] = filter_cited_pmids_for_scope(paper_scope, raw_cited)
        if paper_scope != "core_germline_nf1":
            suffix = f" (dropped {len(raw_cited)} cited_primary_pmids)" if raw_cited else ""
            log(f"Skipping auto-queue for #{issue_num} (paper_scope={paper_scope}){suffix}")

        if dirk_out["status"] != "ok":
            result["final_status"] = f"dirk_{dirk_out['status']}"
            return result

        primary_ids = dirk_out.get("primary_pending_ids", [])
        if not primary_ids:
            result["final_status"] = "completed_catalogue_or_secondary_only"
            return result

        # ── Stage 2: Otto ──────────────────────────────────────────────────────
        otto_wt = f"/home/gway/repos/nf1-swarm-otto-i{issue_num}"
        otto_branch = f"otto/ground-{pmid}-i{issue_num}"
        ids_csv = ", ".join(primary_ids)
        otto_prompt = f"""You are Otto (nf1-swarm). Read AGENTS.md, .hermes/profiles/otto/SOUL.md, and .hermes/agentic_harness/skills/role_skills/otto/nf1-ground-claims/SKILL.md.

Task: FETA Stage-2 grounding for Issue #{issue_num} (PMID:{pmid}, Dirk commit {dirk_out['commit_sha']}).
Ground ONLY these primary pending claim IDs: {ids_csv}
SKIP all `source_tier: secondary` claims.

Steps:
1. Create an isolated worktree from origin/main:
   `scripts/new_worktree.sh otto {otto_branch} i{issue_num} --base origin/main`
   Work strictly inside `{otto_wt}`. NEVER touch `{REPO}`.
2. Ground all listed primary claims (canonical CURIEs via `scripts/identifier_lookups.py`, OLS4, HGNC, SRI Node Normalizer, RTX-KG2; leave `semantic_triple: null` / claim-only whenever no Biolink predicate fits cleanly; append `grounded` event with `date +%F`; record ontology versions in `notes`).
3. Validate with `claim_validator.py` and `check_claim_folders.py` (all PASS).
4. Commit in `{otto_wt}` (`ontology(otto): ground {len(primary_ids)} claims from PMID {pmid} (issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`).
5. Push safely and clean up the worktree using the serialized helper:
   `uv run python {QUEUE_CLI} push-worktree --worktree {otto_wt} --remove`
6. Post `[Otto] STATUS:` comment on issue #{issue_num} via `gh issue comment {issue_num} --body-file ...` (ZERO `@` handles).

Do NOT accept/reject claims, do NOT open a PR, and do NOT close issue #{issue_num}. Return the exact JSON via `finish`."""

        otto_out = await agent(
            otto_prompt,
            schema=OTTO_SCHEMA,
            role=f"Otto #{issue_num} (PMID:{pmid})",
            workspace="inherit",
        )
        result["stages"]["otto"] = otto_out
        if otto_out["status"] != "ok":
            result["final_status"] = f"otto_{otto_out['status']}"
            return result

        # ── Optional Stage 2.5: Archie ─────────────────────────────────────────
        if INCLUDE_ARCHIE and dirk_out.get("needs_archie"):
            archie_prompt = f"""You are Archie (nf1-swarm). Read AGENTS.md, .hermes/profiles/archie/SOUL.md, and .hermes/agentic_harness/skills/role_skills/archie/nf1-verify-claims/SKILL.md.

Task: Independently verify the flagged claims from Issue #{issue_num} (PMID:{pmid}).
Reason flagged by Dirk: {dirk_out.get('archie_reason', 'erratum or quote/number verification needed')}
{"Local PDF path (for scanned-page verification via pdftoppm + read_file): `" + local_pdf + "`" if local_pdf else ""}
Claims: {ids_csv}

Read-only verification: do NOT edit any files or switch branches. Post `[Archie] STATUS:` comment on issue #{issue_num} (ZERO `@` handles) reporting SUPPORTED or CONTRADICTED with verbatim evidence. Return the exact JSON via `finish`."""

            archie_out = await agent(
                archie_prompt,
                schema=ARCHIE_SCHEMA,
                role=f"Archie #{issue_num} (PMID:{pmid})",
                workspace="inherit",
            )
            result["stages"]["archie"] = archie_out
            if archie_out["status"] != "supported":
                result["final_status"] = f"archie_{archie_out['status']}_held_for_pi"
                return result

        # ── Stage 3: Rey ───────────────────────────────────────────────────────
        rey_wt = f"/home/gway/repos/nf1-swarm-rey-i{issue_num}"
        rey_branch = f"rey/curate-{pmid}-i{issue_num}"
        rey_prompt = f"""You are Rey (nf1-swarm). Read AGENTS.md, .hermes/profiles/rey/SOUL.md, and .hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/SKILL.md.

Task: Stage-3 curation for Issue #{issue_num} (PMID:{pmid}, Otto commit {otto_out['commit_sha']}).
Curate ONLY these grounded primary pending claim IDs: {ids_csv}
SKIP all `source_tier: secondary` claims.

Steps:
1. Create an isolated worktree from origin/main:
   `scripts/new_worktree.sh rey {rey_branch} i{issue_num} --base origin/main`
   Work strictly inside `{rey_wt}`. NEVER touch `{REPO}`.
2. Review each claim strictly against its verbatim `source_quote` and schema rules. Use the repo's official curation helpers (`accept_claim` / `reject_claim`, dates from `date +%F`).
3. Validate ALL of:
   - `uv run pytest tests/code scientific-governance -q`
   - `uv run python scientific-governance/claim-validation-harness/claim_validator.py`
   - `uv run python scripts/check_claim_folders.py`
   All must PASS with 0 failures before pushing.
4. Commit in `{rey_wt}` (`curation(rey): curate {len(primary_ids)} claims from PMID {pmid} (issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`).
5. Push safely and clean up the worktree using the serialized helper:
   `uv run python {QUEUE_CLI} push-worktree --worktree {rey_wt} --remove`
6. Post `[Rey] STATUS:` comment on issue #{issue_num} via `gh issue comment {issue_num} --body-file ...` (ZERO `@` handles).

Do NOT write to Neo4j (Kim is held per #180), do NOT open a PR, and do NOT close issue #{issue_num}. Return the exact JSON via `finish`."""

        rey_out = await agent(
            rey_prompt,
            schema=REY_SCHEMA,
            role=f"Rey #{issue_num} (PMID:{pmid})",
            workspace="inherit",
        )
        result["stages"]["rey"] = rey_out
        result["final_status"] = "completed_through_rey" if rey_out["status"] == "ok" else f"rey_{rey_out['status']}"
        return result

    except Exception as exc:
        result["final_status"] = f"error:{type(exc).__name__}"
        result["error"] = str(exc)
        log(f"ERROR on issue #{issue_num} (PMID:{pmid}): {exc}")
        return result


# ── Main wave loop ─────────────────────────────────────────────────────────────
phase("Initialize")
log(
    f"Starting NF1 claim pipeline: max_papers={MAX_PAPERS}, concurrency={CONCURRENCY}, "
    f"oa_only={OA_ONLY}, auto_queue_cited={AUTO_QUEUE_CITED}, dry_run={DRY_RUN}, stop_after=rey (no Kim/graph)"
)

attempted_issues: set[int] = set()
all_results: list[dict] = []
total_queued_issues: list[dict] = []
wave = 0

while len(all_results) < MAX_PAPERS:
    wave += 1
    remaining = MAX_PAPERS - len(all_results)
    batch_size = min(CONCURRENCY, remaining)

    list_args = ["list-ready", "--limit", str(batch_size + len(attempted_issues))]
    if not OA_ONLY:
        list_args.append("--include-non-oa")
    if PRIMARY_ONLY:
        list_args.append("--primary-only")
    if EXPLICIT_ISSUES:
        list_args.extend(["--issues", *[str(i) for i in EXPLICIT_ISSUES]])

    candidates = [
        c for c in run_queue_cli(*list_args)
        if c["issue_number"] not in attempted_issues
    ][:batch_size]

    if not candidates:
        log(f"Wave {wave}: no more ready [DIRK] issues found. Stopping.")
        break

    phase(f"Wave {wave} ({len(candidates)} papers)")
    log(f"Wave {wave} dispatching: " + ", ".join(f"#{c['issue_number']}(PMID:{c['pmid']})" for c in candidates))

    if DRY_RUN:
        for c in candidates:
            attempted_issues.add(c["issue_number"])
            all_results.append({"issue_number": c["issue_number"], "pmid": c["pmid"], "final_status": "dry_run"})
        continue

    for c in candidates:
        attempted_issues.add(c["issue_number"])

    wave_results = await parallel(candidates, process_one_paper)
    all_results.extend(wave_results)

    for r in wave_results:
        log(f"  Issue #{r['issue_number']} (PMID:{r['pmid']}): {r['final_status']} (scope={r.get('paper_scope')})")
        if AUTO_QUEUE_CITED and r.get("paper_scope") == "core_germline_nf1" and r.get("cited_primary_pmids"):
            q_args = [
                "queue-cited",
                "--source-issue", str(r["issue_number"]),
                "--max-new", str(MAX_NEW_PER_PAPER),
                "--pmids", *r["cited_primary_pmids"],
            ]
            if OA_ONLY:
                q_args.append("--oa-only")
            q_res = run_queue_cli(*q_args)
            created = q_res.get("created", [])
            total_queued_issues.extend(created)
            log(
                f"    Auto-queue from #{r['issue_number']}: "
                f"{len(created)} new issues opened, {len(q_res.get('duplicates', []))} duplicates skipped"
            )

phase("Summary")
subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)
end_sha = git_rev_parse("origin/main")
finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

accepted_ids = [
    cid
    for r in all_results
    for cid in (r.get("stages", {}).get("rey", {}) or {}).get("accepted_ids", [])
]
rejected_ids = [
    cid
    for r in all_results
    for cid in (r.get("stages", {}).get("rey", {}) or {}).get("rejected_ids", [])
]

paper_scope_counts = {
    scope: sum(1 for r in all_results if r.get("paper_scope") == scope)
    for scope in ("core_germline_nf1", "somatic_or_peripheral", "off_topic")
}

summary = {
    "run_id": RUN_ID,
    "started_at": STARTED_AT,
    "finished_at": finished_at,
    "start_sha": START_SHA,
    "end_sha": end_sha,
    "args": {
        "max_papers": MAX_PAPERS,
        "concurrency": CONCURRENCY,
        "oa_only": OA_ONLY,
        "primary_only": PRIMARY_ONLY,
        "auto_queue_cited": AUTO_QUEUE_CITED,
        "max_new_issues_per_paper": MAX_NEW_PER_PAPER,
        "include_archie": INCLUDE_ARCHIE,
        "issues": EXPLICIT_ISSUES,
        "dry_run": DRY_RUN,
    },
    "papers_attempted": len(all_results),
    "completed_through_rey": sum(1 for r in all_results if r["final_status"] == "completed_through_rey"),
    "paper_scope_counts": paper_scope_counts,
    "accepted_ids": accepted_ids,
    "rejected_ids": rejected_ids,
    "new_issues_queued": len(total_queued_issues),
    "queued_issues": total_queued_issues,
    "held_or_blocked": [
        {"issue_number": r["issue_number"], "pmid": r["pmid"], "final_status": r["final_status"]}
        for r in all_results
        if r["final_status"] not in ("completed_through_rey", "completed_catalogue_or_secondary_only", "dirk_skipped", "dry_run")
    ],
    "results": all_results,
}

if LOG_RUN and not DRY_RUN:
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(summary, tf, indent=2)
        rec_path = tf.name
    try:
        log_res = run_queue_cli("log-run", "--record-file", rec_path, "--commit-push")
        summary["run_log"] = log_res
        log(f"Logged run {RUN_ID} to swarm_memory/claim_pipeline_runs_log.jsonl (commit {log_res.get('pushed_sha')})")
    finally:
        Path(rec_path).unlink(missing_ok=True)

print(json.dumps(summary, indent=2))
