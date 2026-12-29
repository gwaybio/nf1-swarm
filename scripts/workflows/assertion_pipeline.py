"""Antigravity `run_workflow` script: NF1 Assertion synthesis & curation pipeline.

Complete end-to-end round trip:
  - Phase 0 (optional, when `mine_papers > 0`): Dirk mines explicit open scientific
    questions from unmined closed OA paper Discussions (0 GitHub API calls), verifies
    100% verbatim `discussion_quote`s, and commits+pushes chunks atomically via
    `question_queue.py record-mined-batch --push`.
  - Phase 1 (optional, `run_otto_qc=True`): Otto runs Question QC, CURIE grounding,
    deduplication, and `score-readiness --write` on all `status: "raw"` rows.
  - Phase 2: Processes `status: "ready"` questions from `questions/backlog.jsonl`
    (or an explicit `question_ids` list) pinned to `corpus_commit = origin/main`.

Each question runs in its own isolated 1-per-Assertion slot:
    Stan -> H2 -> [Archie H9] -> Agnes (1 isolated Agnes per Assertion)
      -> optional 1 revision round (Stan revise -> H2 -> Agnes re-audit)
      -> optional Rey tie-breaker ONLY if Stan & Agnes still disagree after 1 return round.

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/assertion_pipeline.py",
        Description="Run NF1 Assertion pipeline (Dirk -> Otto -> Stan -> H2 -> [Archie H9] -> Agnes -> [Rey])",
        Args={
            "mine_papers": 0,             # Phase 0: unmined closed OA papers to mine via Dirk (0 = skip Phase 0)
            "random_sample": False,       # shuffle unmined OA papers with random_seed before taking [:mine_papers]
            "random_seed": 42,            # RNG seed for random_sample
            "mine_batch_size": 5,         # sliced Discussions per read-only Dirk batch
            "mine_chunk_size": 100,       # papers per checkpointed fetch->mine->push chunk
            "fetch_concurrency": 3,       # polite parallel fetch slots (NCBI/EPMC friendly)
            "fetch_delay": 0.4,           # seconds to pause per fetch slot
            "dirk_model": "flash",        # inherit | pro | flash | flash_lite
            "ingest_github_questions": False,  # Phase 0b: ingest open [QUESTION] GitHub issues before Otto QC (False = 0 GitHub API calls)
            "run_otto_qc": True,          # Phase 1: run Otto Question QC on status: "raw" rows
            "max_questions": 5,           # max ready questions to process in Phase 2
            "concurrency": 5,             # parallel Assertion slots / Dirk batches
            "question_ids": [],           # optional explicit question_id list, e.g. ["Q_37e58104"]
            "include_archie": True,       # run Archie H9 premise check when Agnes disputes a claim quote
            "include_rey_tiebreaker": True,  # escalate to Rey ONLY if Stan & Agnes still disagree after 1 return round
            "otto_model": "inherit",      # inherit | pro | flash | flash_lite
            "stan_model": "inherit",      # inherit | pro | flash | flash_lite
            "agnes_model": "inherit",     # inherit | pro | flash | flash_lite
            "archie_model": "inherit",    # inherit | pro | flash | flash_lite
            "rey_model": "inherit",       # inherit | pro | flash | flash_lite
            "dry_run": False,             # True -> list selected questions without spawning agents
        },
    )
"""
import asyncio
import importlib.util
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")
BACKLOG_PATH = REPO / "questions" / "backlog.jsonl"
QUEUE_CLI = REPO / "scripts" / "claim_pipeline_queue.py"

_DM_PATH = REPO / "scripts" / "discussion_miner.py"
_DM_SPEC = importlib.util.spec_from_file_location("nf1_discussion_miner", _DM_PATH)
_DM_MOD = importlib.util.module_from_spec(_DM_SPEC)
sys.modules[_DM_SPEC.name] = _DM_MOD
_DM_SPEC.loader.exec_module(_DM_MOD)

VALID_MODEL_TIERS = frozenset({"inherit", "pro", "flash", "flash_lite"})

MINE_PAPERS = max(0, int(args.get("mine_papers", 0)))
RANDOM_SAMPLE = bool(args.get("random_sample", False))
RANDOM_SEED = int(args.get("random_seed", 42))
MINE_BATCH_SIZE = max(1, int(args.get("mine_batch_size", 5)))
MINE_CHUNK_SIZE = max(1, int(args.get("mine_chunk_size", 100)))
FETCH_CONCURRENCY = max(1, int(args.get("fetch_concurrency", 3)))
FETCH_DELAY = max(0.0, float(args.get("fetch_delay", 0.4)))
DIRK_MODEL = str(args.get("dirk_model") or "flash").strip()
INGEST_GITHUB_QUESTIONS = bool(args.get("ingest_github_questions", False))

MAX_QUESTIONS = max(1, int(args.get("max_questions", 5)))
CONCURRENCY = max(1, int(args.get("concurrency", 5)))
EXPLICIT_QUESTION_IDS = [str(q).strip() for q in (args.get("question_ids") or []) if str(q).strip()]
RUN_OTTO_QC = bool(args.get("run_otto_qc", True))
INCLUDE_ARCHIE = bool(args.get("include_archie", True))
INCLUDE_REY_TIEBREAKER = bool(args.get("include_rey_tiebreaker", True))
OTTO_MODEL = str(args.get("otto_model") or "inherit").strip()
STAN_MODEL = str(args.get("stan_model") or "inherit").strip()
AGNES_MODEL = str(args.get("agnes_model") or "inherit").strip()
ARCHIE_MODEL = str(args.get("archie_model") or "inherit").strip()
REY_MODEL = str(args.get("rey_model") or "inherit").strip()
DRY_RUN = bool(args.get("dry_run", False))

for _label, _tier in (
    ("dirk_model", DIRK_MODEL),
    ("otto_model", OTTO_MODEL),
    ("stan_model", STAN_MODEL),
    ("agnes_model", AGNES_MODEL),
    ("archie_model", ARCHIE_MODEL),
    ("rey_model", REY_MODEL),
):
    if _tier not in VALID_MODEL_TIERS:
        raise ValueError(f"Invalid {_label}={_tier!r}; expected one of {sorted(VALID_MODEL_TIERS)}")


def git_rev_parse(ref: str, *, short: bool = False) -> str:
    cmd = ["git", "rev-parse"]
    if short:
        cmd.append("--short")
    cmd.append(ref)
    res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def load_ready_questions(
    backlog_path: Path,
    *,
    question_ids: list[str],
    max_questions: int,
) -> tuple[list[dict], list[str]]:
    """Select target questions from `questions/backlog.jsonl`.

    If `question_ids` is non-empty, selects those exact IDs in requested order.
    Otherwise selects `status == "ready"` questions sorted by corpus readiness
    (`corpus_claim_count` desc, `corpus_pmid_count` desc, `question_id` asc).
    """
    if not backlog_path.is_file():
        return [], list(question_ids)

    all_rows: list[dict] = []
    for raw_line in backlog_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if isinstance(rec, dict):
            all_rows.append(rec)

    if question_ids:
        by_id = {str(r.get("question_id")): r for r in all_rows if r.get("question_id")}
        selected: list[dict] = []
        missing: list[str] = []
        for qid in question_ids:
            if qid in by_id:
                selected.append(by_id[qid])
            else:
                missing.append(qid)
        return selected[:max_questions], missing

    ready = [r for r in all_rows if r.get("status") == "ready" and not r.get("assertion_id")]
    ready.sort(
        key=lambda r: (
            -int(r.get("corpus_claim_count") or 0),
            -int(r.get("corpus_pmid_count") or 0),
            str(r.get("question_id") or ""),
        )
    )
    return ready[:max_questions], []


def format_entity_hints(item: dict) -> str:
    entities = item.get("target_entities") or []
    if not entities:
        return "None provided."
    parts = []
    for e in entities:
        name = e.get("name") or ""
        curie = e.get("curie")
        label = e.get("label")
        if curie:
            parts.append(f"{name} ({curie}{f', {label}' if label else ''})")
        elif name:
            parts.append(f"{name} (ungrounded)")
    return "; ".join(parts) if parts else "None provided."


STAN_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["proposed", "revised", "blocked", "skipped"]},
        "question_id": {"type": "string"},
        "pending_id": {"type": ["string", "null"]},
        "draft_path": {"type": ["string", "null"]},
        "verdict": {
            "type": ["string", "null"],
            "enum": ["established", "supported", "conflicting", "refuted", "insufficient", None],
        },
        "independent_study_count": {"type": ["integer", "null"]},
        "commit_sha": {"type": ["string", "null"]},
        "summary": {"type": "string"},
    },
    "required": [
        "status",
        "question_id",
        "pending_id",
        "draft_path",
        "verdict",
        "independent_study_count",
        "commit_sha",
        "summary",
    ],
}

AGNES_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["accept", "reject", "return", "needs_archie", "blocked"]},
        "pending_id": {"type": "string"},
        "final_assertion_id": {"type": ["string", "null"]},
        "disputed_claim_ids": {"type": "array", "items": {"type": "string"}},
        "archie_reason": {"type": "string"},
        "return_or_reject_reason": {"type": "string"},
        "commit_sha": {"type": ["string", "null"]},
        "summary": {"type": "string"},
    },
    "required": [
        "decision",
        "pending_id",
        "final_assertion_id",
        "disputed_claim_ids",
        "archie_reason",
        "return_or_reject_reason",
        "commit_sha",
        "summary",
    ],
}

ARCHIE_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["supported", "contradicted", "blocked"]},
        "supported_ids": {"type": "array", "items": {"type": "string"}},
        "contradicted_ids": {"type": "array", "items": {"type": "string"}},
        "blocked_ids": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["status", "supported_ids", "contradicted_ids", "blocked_ids", "summary"],
}

REY_TIEBREAKER_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["accept", "reject", "hold"]},
        "pending_id": {"type": "string"},
        "final_assertion_id": {"type": ["string", "null"]},
        "commit_sha": {"type": ["string", "null"]},
        "summary": {"type": "string"},
    },
    "required": ["decision", "pending_id", "final_assertion_id", "commit_sha", "summary"],
}


def build_stan_propose_prompt(item: dict, *, corpus_commit: str, pending_id: str, draft_path: str) -> str:
    qid = item["question_id"]
    question = item["question"]
    hints = format_entity_hints(item)
    source_pmid = item.get("source_pmid") or "none"
    quote = item.get("discussion_quote") or ""
    trigger = item.get("trigger") or "paper_discussion"
    return (
        f"You are Stan deriving ONE Assertion for question `{qid}`.\n"
        f"Read `{REPO}/.hermes/profiles/stan/SOUL.md` and "
        f"`{REPO}/.hermes/agentic_harness/skills/role_skills/stan/nf1-assess-evidence/SKILL.md`, and follow `AGENTS.md`.\n\n"
        f"## Assignment\n"
        f"- Question ID: `{qid}`\n"
        f"- Question: {question}\n"
        f"- Trigger: `{trigger}` (source PMID: `{source_pmid}`)\n"
        f"- Discussion quote: {quote}\n"
        f"- Otto entity hints (QUERY HINTS ONLY — do not restrict retrieval to these): {hints}\n"
        f"- Pinned `corpus_commit`: `{corpus_commit}`\n"
        f"- Assigned `pending_id`: `{pending_id}`\n"
        f"- Scratch draft path: `{draft_path}`\n\n"
        f"## Procedure (Read-Only Repo — ZERO git worktree / commit / push)\n"
        f"1. Do **NOT** create a git worktree, do **NOT** edit `{REPO}`, and do **NOT** commit or push. "
        f"Run read-only retrieval against `{REPO}` pinned at `{corpus_commit}`.\n"
        f"2. Run mandatory H8 primary retrieval pinned at `{corpus_commit}` (with inline quotes):\n"
        f"   `uv run python scripts/group_claims.py search --rev {corpus_commit} --with-quotes --query \"...\" [--entity CURIE ...]`\n"
        f"   Use Otto's `target_entities` as query hints only; also run at least one distinct adversarial `counter_search` "
        f"(different query/args searching for null, opposing, or qualifying evidence).\n"
        f"3. Read full claim records for key/cited claims via `uv run python scripts/evidence_packet.py --rev {corpus_commit} <IDs...>`.\n"
        f"   Never cite unaccepted or secondary claims, never invent PMIDs/numbers from memory, and never add `confidence_score`.\n"
        f"4. Synthesize the Assertion JSON and write it directly to `{draft_path}` with:\n"
        f"   - `assertion_id`: `\"{pending_id}\"`\n"
        f"   - `status`: `\"pending\"`\n"
        f"   - `derivation.corpus_commit`: `\"{corpus_commit}\"` and complete `tools_run` + `claims_read`\n"
        f"   - `curation_history`: `[{{\"event\": \"proposed\", \"agent\": \"Stan\", \"date\": \"YYYY-MM-DD\", \"note\": \"...\"}}]`\n"
        f"5. Validate with H2: `uv run python scientific-governance/claim-validation-harness/assertion_validator.py {draft_path}` (must PASS).\n"
        f"6. Never accept your own Assertion, never edit claims, never touch PR-protected paths, and never use `@` handles.\n"
        f"Return your structured result via `finish` with `pending_id: \"{pending_id}\"`, `draft_path: \"{draft_path}\"`, and `commit_sha: null`."
    )


def build_stan_revise_prompt(
    item: dict,
    *,
    pending_id: str,
    draft_path: str,
    corpus_commit: str,
    feedback: str,
    archie_note: str,
) -> str:
    qid = item["question_id"]
    archie_block = f"- Archie H9 premise-check result: {archie_note}\n" if archie_note else ""
    return (
        f"You are Stan revising pending Assertion `{pending_id}` for question `{qid}` (revision round 1 of 1).\n"
        f"Read `{REPO}/.hermes/profiles/stan/SOUL.md` and "
        f"`{REPO}/.hermes/agentic_harness/skills/role_skills/stan/nf1-assess-evidence/SKILL.md`, and follow `AGENTS.md`.\n\n"
        f"## Revision Context\n"
        f"- Question: {item['question']}\n"
        f"- Scratch draft file: `{draft_path}`\n"
        f"- Pinned `corpus_commit`: `{corpus_commit}`\n"
        f"- Agnes feedback: {feedback}\n"
        f"{archie_block}\n"
        f"## Procedure (Read-Only Repo — ZERO git worktree / commit / push)\n"
        f"1. Do **NOT** create a git worktree, do **NOT** edit `{REPO}`, and do **NOT** commit or push.\n"
        f"2. Read `{draft_path}` and address every substantive point in Agnes's feedback using "
        f"`uv run python scripts/group_claims.py search --rev {corpus_commit} --with-quotes ...` "
        f"and `uv run python scripts/evidence_packet.py --rev {corpus_commit} ...` as needed.\n"
        f"3. Update `{draft_path}` in place and append BOTH curation_history events:\n"
        f'   - `{{"event": "returned", "agent": "Agnes", "date": "YYYY-MM-DD", "note": "<concise summary of Agnes feedback>"}}`\n'
        f'   - `{{"event": "revised", "agent": "Stan", "date": "YYYY-MM-DD", "note": "<what changed>"}}`\n'
        f"4. Re-validate with H2: `uv run python scientific-governance/claim-validation-harness/assertion_validator.py {draft_path}` (must PASS).\n"
        f"5. Never accept your own Assertion, never edit claims, and never use `@` handles.\n"
        f"Return your structured result via `finish` with `status: \"revised\"`, `pending_id: \"{pending_id}\"`, `draft_path: \"{draft_path}\"`, and `commit_sha: null`."
    )


def build_agnes_prompt(
    item: dict,
    *,
    pending_id: str,
    draft_path: str,
    corpus_commit: str,
    round_num: int,
    will_escalate_to_rey: bool,
    archie_note: str,
    wt: str,
    branch: str,
    suffix: str,
) -> str:
    qid = item["question_id"]
    archie_block = f"- Archie H9 premise-check result: {archie_note}\n" if archie_note else ""
    if round_num == 1 or will_escalate_to_rey:
        return_instructions = (
            f"   - **`return`**: If there are substantive evidence/reasoning gaps Stan should fix, do **NOT** create a git worktree "
            f"and do **NOT** commit or push. Simply return `decision: \"return\"`, a detailed `return_or_reject_reason`, and `commit_sha: null` "
            f"(Stan will revise `{draft_path}` in-place).\n"
        )
    else:
        return_instructions = (
            f"   - **`return`**: If substantive gaps still remain on Round 2, create ONE worktree "
            f"(`git fetch origin main && scripts/new_worktree.sh agnes {branch} {suffix} --base origin/main`), "
            f"copy `{draft_path}` to `{wt}/assertions/pending/{pending_id}.json`, run "
            f"`uv run python scripts/reserve_assertion_id.py return {pending_id} --agent Agnes --reason \"...\"`, "
            f"commit (`UV_FROZEN=1 git add assertions/ && UV_FROZEN=1 git commit` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), "
            f"and push via `uv run python {QUEUE_CLI} push-worktree --worktree {wt} --remove` so the held draft persists for Gregory (PI).\n"
        )
    return (
        f"You are Agnes independently auditing ONE pending Assertion `{pending_id}` (question `{qid}`, audit round {round_num}).\n"
        f"Read `{REPO}/.hermes/profiles/agnes/SOUL.md` and "
        f"`{REPO}/.hermes/agentic_harness/skills/role_skills/agnes/nf1-curate-assertions/SKILL.md`, and follow `AGENTS.md`.\n\n"
        f"## Audit Target\n"
        f"- Question: {item['question']}\n"
        f"- Scratch draft file: `{draft_path}`\n"
        f"- Pinned `corpus_commit`: `{corpus_commit}`\n"
        f"{archie_block}\n"
        f"## Procedure\n"
        f"1. Run your independent audit read-only against `{REPO}` FIRST (do NOT create a git worktree until you are ready to commit a final decision):\n"
        f"   - Read `{draft_path}` and check for duplicates:\n"
        f"     `uv run python scripts/find_similar_assertions.py {draft_path} assertions/accepted/`\n"
        f"   - Independently search accepted claims at `{corpus_commit}` via "
        f"`uv run python scripts/group_claims.py search --rev {corpus_commit} --with-quotes ...` "
        f"and `uv run python scripts/evidence_packet.py --rev {corpus_commit} ...` for contrary results, larger studies, or failed replications.\n"
        f"2. Choose ONE decision:\n"
        f"   - **`accept`**: If sound (you may apply minor hygiene/calibration fixes directly — e.g., scope/wording precision, "
        f"citation hygiene, or notes — without rewriting a wrong conclusion), create ONE worktree:\n"
        f"     `git fetch origin main && scripts/new_worktree.sh agnes {branch} {suffix} --base origin/main`\n"
        f"     Copy `{draft_path}` to `{wt}/assertions/pending/{pending_id}.json` (applying any minor fixes there), re-validate with "
        f"`uv run python scientific-governance/claim-validation-harness/assertion_validator.py assertions/pending/{pending_id}.json`, "
        f"accept via `uv run python scripts/reserve_assertion_id.py accept {pending_id} --agent Agnes --note \"...\"`, "
        f"commit (`UV_FROZEN=1 git add assertions/ && UV_FROZEN=1 git commit` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), and push via "
        f"`uv run python {QUEUE_CLI} push-worktree --worktree {wt} --remove`.\n"
        f"   - **`reject`**: If fundamentally invalid or unsalvageable, create ONE worktree "
        f"(`git fetch origin main && scripts/new_worktree.sh agnes {branch} {suffix} --base origin/main`), "
        f"copy `{draft_path}` to `{wt}/assertions/pending/{pending_id}.json`, run "
        f"`uv run python scripts/reserve_assertion_id.py reject {pending_id} --agent Agnes --reason \"...\"`, "
        f"commit (`UV_FROZEN=1 git add assertions/ && UV_FROZEN=1 git commit` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), "
        f"and push via `uv run python {QUEUE_CLI} push-worktree --worktree {wt} --remove`.\n"
        f"{return_instructions}"
        f"   - **`needs_archie`**: If a cited claim's verbatim quote or factual accuracy against its source paper is in doubt, "
        f"do **NOT** create a git worktree, edit, or push; return `disputed_claim_ids`, `archie_reason`, and `commit_sha: null`.\n"
        f"3. Never edit `{REPO}`, never edit claim files, never touch PR-protected paths, and never use `@` handles.\n"
        f"Return your structured decision via `finish`."
    )


def build_archie_prompt(pending_id: str, disputed_claim_ids: list[str], reason: str) -> str:
    return (
        f"You are Archie performing a read-only H9 premise check for pending Assertion `{pending_id}`.\n"
        f"Read `{REPO}/.hermes/profiles/archie/SOUL.md` and "
        f"`{REPO}/.hermes/agentic_harness/skills/role_skills/archie/nf1-verify-claims/SKILL.md`, and follow `AGENTS.md`.\n\n"
        f"## Scope\n"
        f"- Disputed claim IDs: `{disputed_claim_ids}`\n"
        f"- Agnes's concern: {reason}\n\n"
        f"## Procedure\n"
        f"1. Read each claim JSON in `claims/accepted/<claim_id>.json`.\n"
        f"2. Verify each claim's verbatim `source_quote`, numbers, and interpretation against its source paper (via PubMed/PMC / `literature/fetcher.py`).\n"
        f"3. Strictly read-only: do NOT edit files, commit, push, or use `@` handles.\n"
        f"Return `supported`, `contradicted`, or `blocked` with per-ID lists and a concise evidence summary via `finish`."
    )


def build_rey_tiebreaker_prompt(
    item: dict,
    *,
    pending_id: str,
    draft_path: str,
    corpus_commit: str,
    disagreement_summary: str,
    wt: str,
    branch: str,
    suffix: str,
) -> str:
    qid = item["question_id"]
    return (
        f"You are Rey acting as PI-level tie-breaker for pending Assertion `{pending_id}` (question `{qid}`) "
        f"after Stan and Agnes still disagreed following 1 revision round.\n"
        f"Read `{REPO}/.hermes/profiles/rey/SOUL.md`, "
        f"`{REPO}/.hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/SKILL.md`, and "
        f"`{REPO}/.hermes/agentic_harness/skills/role_skills/agnes/nf1-curate-assertions/SKILL.md`, and follow `AGENTS.md`.\n\n"
        f"## Tie-Breaker Context\n"
        f"- Question: {item['question']}\n"
        f"- Scratch draft file: `{draft_path}`\n"
        f"- Pinned `corpus_commit`: `{corpus_commit}`\n"
        f"- Summary of Stan vs Agnes disagreement: {disagreement_summary}\n\n"
        f"## Procedure\n"
        f"1. Create ONE fresh worktree from `origin/main`:\n"
        f"   `git fetch origin main && scripts/new_worktree.sh rey {branch} {suffix} --base origin/main`\n"
        f"   Work strictly inside `{wt}` and copy `{draft_path}` to `{wt}/assertions/pending/{pending_id}.json`.\n"
        f"2. Inspect `assertions/pending/{pending_id}.json`, its `curation_history`, and the underlying accepted claims at `{corpus_commit}`.\n"
        f"3. Make a final binding decision:\n"
        f"   - **`accept`**: Re-validate with `assertion_validator.py`, run "
        f"`uv run python scripts/reserve_assertion_id.py accept {pending_id} --agent Rey --note \"...\"`, "
        f"commit (`UV_FROZEN=1 git add assertions/ && UV_FROZEN=1 git commit` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), and push via "
        f"`uv run python {QUEUE_CLI} push-worktree --worktree {wt} --remove`.\n"
        f"   - **`reject`**: Run `uv run python scripts/reserve_assertion_id.py reject {pending_id} --agent Rey --reason \"...\"`, "
        f"commit, and push via `push-worktree --remove`.\n"
        f"   - **`hold`**: Leave `assertions/pending/{pending_id}.json` pending for Gregory (PI); commit it and push via `push-worktree --remove`.\n"
        f"4. Never touch PR-protected paths and never use `@` handles.\n"
        f"Return your structured binding decision via `finish`."
    )


async def process_one_question(item: dict, *, corpus_commit: str, scratch_dir: Path) -> dict:
    """Run one question through Stan -> H2 -> [Archie H9] -> Agnes -> [revise] -> [Rey]."""
    qid = item["question_id"]
    short_tag = f"{qid.lower()}-{uuid.uuid4().hex[:4]}"
    assigned_pending_id = f"pending_{uuid.uuid4().hex[:8]}"
    draft_path = str(scratch_dir / f"{assigned_pending_id}.json")
    result: dict = {
        "question_id": qid,
        "question": item["question"],
        "corpus_commit": corpus_commit,
        "pending_id": None,
        "final_assertion_id": None,
        "final_status": "unknown",
        "stages": {},
    }

    try:
        # ── Stage 1: Stan proposes (read-only repo, writes to scratch_dir) ───
        stan_res = await agent(
            build_stan_propose_prompt(
                item,
                corpus_commit=corpus_commit,
                pending_id=assigned_pending_id,
                draft_path=draft_path,
            ),
            schema=STAN_SCHEMA,
            role=f"Stan {qid}",
            workspace="inherit",
            model=STAN_MODEL,
        )
        result["stages"]["stan_propose"] = stan_res
        pending_id = stan_res.get("pending_id") or assigned_pending_id
        draft_path = stan_res.get("draft_path") or draft_path
        result["pending_id"] = pending_id

        if stan_res.get("status") != "proposed" or not pending_id:
            result["final_status"] = f"stan_{stan_res.get('status', 'blocked')}"
            return result

        # ── Stage 2: Agnes audit loop (up to 1 Stan revision round + optional Archie H9) ──
        revisions_done = 0
        agnes_attempt = 0
        archie_runs = 0
        archie_note = ""
        last_agnes: dict = {}

        while True:
            agnes_attempt += 1
            round_num = revisions_done + 1
            agnes_suffix = f"a{agnes_attempt}-{short_tag}"
            agnes_wt = f"/home/gway/repos/nf1-swarm-agnes-{agnes_suffix}"
            agnes_branch = f"agnes/curate-{agnes_attempt}-{short_tag}"
            agnes_res = await agent(
                build_agnes_prompt(
                    item,
                    pending_id=pending_id,
                    draft_path=draft_path,
                    corpus_commit=corpus_commit,
                    round_num=round_num,
                    will_escalate_to_rey=INCLUDE_REY_TIEBREAKER,
                    archie_note=archie_note,
                    wt=agnes_wt,
                    branch=agnes_branch,
                    suffix=agnes_suffix,
                ),
                schema=AGNES_SCHEMA,
                role=f"Agnes {qid} r{round_num}" + (" (post-Archie)" if archie_runs and agnes_attempt > round_num else ""),
                workspace="inherit",
                model=AGNES_MODEL,
            )
            result["stages"][f"agnes_audit_{agnes_attempt}"] = agnes_res
            last_agnes = agnes_res
            decision = agnes_res.get("decision")

            if decision == "accept":
                result["final_assertion_id"] = agnes_res.get("final_assertion_id")
                result["final_status"] = "accepted"
                return result

            if decision == "reject":
                result["final_assertion_id"] = agnes_res.get("final_assertion_id")
                result["final_status"] = "rejected"
                return result

            if decision == "needs_archie":
                disputed = agnes_res.get("disputed_claim_ids") or []
                if not INCLUDE_ARCHIE or archie_runs >= 1 or not disputed:
                    result["final_status"] = "held_for_archie"
                    return result
                archie_runs += 1
                archie_res = await agent(
                    build_archie_prompt(pending_id, disputed, agnes_res.get("archie_reason") or ""),
                    schema=ARCHIE_SCHEMA,
                    role=f"Archie H9 {qid}",
                    workspace="inherit",
                    model=ARCHIE_MODEL,
                )
                result["stages"][f"archie_h9_{archie_runs}"] = archie_res
                archie_note = f"{archie_res['status']}: {archie_res['summary']}"
                if archie_res.get("status") == "supported":
                    # Re-run fresh Agnes audit with Archie's confirmation
                    continue
                if archie_res.get("status") == "contradicted" and revisions_done < 1:
                    # Send back to Stan to drop/revise contradicted premise
                    decision = "return"
                else:
                    result["final_status"] = f"archie_{archie_res.get('status', 'blocked')}_held_for_pi"
                    return result

            if decision == "return":
                if revisions_done < 1:
                    revisions_done += 1
                    rev_res = await agent(
                        build_stan_revise_prompt(
                            item,
                            pending_id=pending_id,
                            draft_path=draft_path,
                            corpus_commit=corpus_commit,
                            feedback=agnes_res.get("return_or_reject_reason") or agnes_res.get("summary") or "",
                            archie_note=archie_note,
                        ),
                        schema=STAN_SCHEMA,
                        role=f"Stan revise {qid}",
                        workspace="inherit",
                        model=STAN_MODEL,
                    )
                    result["stages"]["stan_revise"] = rev_res
                    if rev_res.get("status") not in ("revised", "proposed"):
                        result["final_status"] = f"stan_revise_{rev_res.get('status', 'blocked')}"
                        return result
                    continue

                # Still disagreed after 1 revision round -> optional Rey tie-breaker
                if INCLUDE_REY_TIEBREAKER:
                    rey_suffix = f"tb-{short_tag}"
                    rey_wt = f"/home/gway/repos/nf1-swarm-rey-{rey_suffix}"
                    rey_branch = f"rey/tiebreak-{short_tag}"
                    disagreement = (
                        f"Initial Agnes return: {(result['stages'].get('agnes_audit_1') or {}).get('return_or_reject_reason', '')}; "
                        f"Post-revision Agnes return: {last_agnes.get('return_or_reject_reason', '') or last_agnes.get('summary', '')}"
                    )
                    rey_res = await agent(
                        build_rey_tiebreaker_prompt(
                            item,
                            pending_id=pending_id,
                            draft_path=draft_path,
                            corpus_commit=corpus_commit,
                            disagreement_summary=disagreement,
                            wt=rey_wt,
                            branch=rey_branch,
                            suffix=rey_suffix,
                        ),
                        schema=REY_TIEBREAKER_SCHEMA,
                        role=f"Rey tiebreaker {qid}",
                        workspace="inherit",
                        model=REY_MODEL,
                    )
                    result["stages"]["rey_tiebreaker"] = rey_res
                    result["final_assertion_id"] = rey_res.get("final_assertion_id")
                    result["final_status"] = f"rey_{rey_res.get('decision', 'hold')}"
                    return result

                result["final_status"] = "disagreed_held_for_pi"
                return result

            result["final_status"] = f"agnes_{decision or 'blocked'}"
            return result

    except Exception as exc:
        result["final_status"] = "error"
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result


def _read_backlog_rows_from_git() -> list[dict]:
    """Read questions/backlog.jsonl from origin/main (falling back to local disk)."""
    res = subprocess.run(
        ["git", "show", "origin/main:questions/backlog.jsonl"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    text = res.stdout if res.returncode == 0 else (BACKLOG_PATH.read_text(encoding="utf-8") if BACKLOG_PATH.is_file() else "")
    rows: list[dict] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if isinstance(rec, dict):
            rows.append(rec)
    return rows


def _accepted_assertion_questions_from_git() -> set[str]:
    """Return normalized question texts already covered by accepted Assertions on origin/main."""
    res = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "origin/main", "assertions/accepted"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    seen: set[str] = set()
    if res.returncode != 0:
        return seen
    for path in res.stdout.splitlines():
        if not path.endswith(".json"):
            continue
        show = subprocess.run(["git", "show", f"origin/main:{path}"], cwd=REPO, capture_output=True, text=True, check=False)
        if show.returncode != 0:
            continue
        try:
            obj = json.loads(show.stdout)
            q = " ".join(str(obj.get("question") or "").lower().split())
            if q:
                seen.add(q)
        except Exception:
            continue
    return seen


OTTO_QC_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string"},
        "commit_sha": {"type": "string"},
        "raw_processed": {"type": "integer"},
        "ready_added": {"type": "integer"},
        "merged_count": {"type": "integer"},
        "dropped_count": {"type": "integer"},
        "summary": {"type": "string"},
    },
    "required": ["status", "commit_sha", "raw_processed", "ready_added", "merged_count", "dropped_count", "summary"],
}


async def run_otto_question_qc(raw_count: int) -> dict:
    """Phase 1: Dispatch Otto (`nf1-curate-questions`) to QC/ground/dedup all `status: raw` rows."""
    wt = f"/home/gway/repos/nf1-swarm-otto-qqc-{RUN_ID}"
    branch = f"otto/question-qc-{RUN_ID}"
    prompt = f"""You are Otto (nf1-swarm). Read .hermes/profiles/otto/SOUL.md and .hermes/agentic_harness/skills/role_skills/otto/nf1-curate-questions/SKILL.md (AGENTS.md is already in your rules).

Task: Run Question QC, CURIE grounding, near-duplicate merging, de-compounding, and `score-readiness --write` on all {raw_count} `status: "raw"` rows in `questions/backlog.jsonl`.

Steps:
1. Create an isolated worktree: `scripts/new_worktree.sh otto {branch} qqc-{RUN_ID} --base origin/main`. Work strictly inside `{wt}`; NEVER touch `{REPO}`.
2. Follow `nf1-curate-questions/SKILL.md`: ground `target_entities` via `scripts/batch_ground_lookup.py` + `knowledge-graph/seeds/entity_names.csv` (zero invented CURIEs), merge near-duplicates preserving `merged_sources`, split multi-part compound questions cleanly (`split_from`), drop non-falsifiable/out-of-scope fluff (`drop_reason`), check `assertions/accepted/*/*.json` for overlap, and run `uv run python scripts/question_queue.py score-readiness --write`.
3. Validate every row of `questions/backlog.jsonl` against `questions/schema.json` and run `uv run --extra dev pytest tests/test_question_queue.py -q`.
4. Commit ONLY `questions/backlog.jsonl` (`UV_FROZEN=1 git commit -m "ontology(otto): QC and ground {raw_count} raw questions ({RUN_ID})"` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`) and push/remove via:
   `uv run python {QUEUE_CLI} push-worktree --worktree {wt} --remove`

Do NOT open a PR and do NOT use `@` handles. Return the exact JSON via `finish`."""
    return await agent(
        prompt,
        schema=OTTO_QC_SCHEMA,
        role=f"Otto Question QC ({raw_count} raw)",
        workspace="inherit",
        model=OTTO_MODEL,
    )


async def run_dirk_discussion_mining() -> dict:
    """Phase 0: Mine open scientific questions from unmined closed OA paper Discussions via Dirk (0 GitHub API calls)."""
    if RANDOM_SAMPLE:
        all_unmined = _DM_MOD.run_question_queue_cli(REPO, "list-unmined-oa", "--limit", "10000")
        rng = random.Random(RANDOM_SEED)
        rng.shuffle(all_unmined)
        unmined = all_unmined[:MINE_PAPERS]
    else:
        unmined = _DM_MOD.run_question_queue_cli(REPO, "list-unmined-oa", "--limit", str(MINE_PAPERS))

    log(
        f"[Phase 0] Found {len(unmined)} unmined OA paper(s) "
        f"(mine_papers={MINE_PAPERS}, random_sample={RANDOM_SAMPLE}, random_seed={RANDOM_SEED}, "
        f"chunk_size={MINE_CHUNK_SIZE}, batch_size={MINE_BATCH_SIZE}, concurrency={CONCURRENCY}, "
        f"fetch_concurrency={FETCH_CONCURRENCY}, fetch_delay={FETCH_DELAY}, dirk_model={DIRK_MODEL})"
    )

    if not unmined:
        return {
            "unmined_checked": 0,
            "chunks_processed": 0,
            "discussions_sliced": 0,
            "skipped_no_full_text": 0,
            "skipped_no_discussion": 0,
            "transient_errors_unrecorded": 0,
            "batches_run": 0,
            "papers_with_questions": 0,
            "papers_no_questions": 0,
            "questions_recorded": 0,
            "quotes_dropped_non_verbatim": 0,
            "commits_pushed": 0,
            "pushed_shas": [],
        }

    chunks = [unmined[i:i + MINE_CHUNK_SIZE] for i in range(0, len(unmined), MINE_CHUNK_SIZE)]
    fetch_sem = asyncio.Semaphore(FETCH_CONCURRENCY)
    agent_sem = asyncio.Semaphore(CONCURRENCY)

    async def _fetch_one(item: dict) -> dict:
        async with fetch_sem:
            try:
                return await asyncio.to_thread(_DM_MOD.fetch_paper_discussion, item, repo_root=REPO)
            finally:
                if FETCH_DELAY > 0:
                    await asyncio.sleep(FETCH_DELAY)

    total_discussions_sliced = 0
    total_skipped_no_full_text = 0
    total_skipped_no_discussion = 0
    total_transient_errors = 0
    total_batches_run = 0
    total_papers_with_questions = 0
    total_papers_no_questions = 0
    total_questions_recorded = 0
    total_dropped_non_verbatim = 0
    commits_pushed = 0
    pushed_shas: list[str] = []

    for chunk_idx, chunk in enumerate(chunks, start=1):
        fetched = await asyncio.gather(*[_fetch_one(item) for item in chunk])

        ready_papers: list[dict] = []
        chunk_outcomes: list[dict] = []
        chunk_no_full_text = 0
        chunk_no_discussion = 0
        chunk_transient = 0

        for p in fetched:
            st = p["status"]
            if st == "ok":
                ready_papers.append(p)
            elif st == "transient_error":
                # NEVER record transient_error in mined_papers.csv -> retries cleanly on future runs
                chunk_transient += 1
            elif st == "no_discussion":
                chunk_no_discussion += 1
                chunk_outcomes.append(
                    {
                        "source_pmid": p["pmid"],
                        "source_issue": p.get("source_issue"),
                        "source_year": p.get("year"),
                        "status": "no_discussion",
                        "questions": [],
                    }
                )
            else:
                chunk_no_full_text += 1
                chunk_outcomes.append(
                    {
                        "source_pmid": p["pmid"],
                        "source_issue": p.get("source_issue"),
                        "source_year": p.get("year"),
                        "status": "no_full_text",
                        "questions": [],
                    }
                )

        total_discussions_sliced += len(ready_papers)
        total_skipped_no_full_text += chunk_no_full_text
        total_skipped_no_discussion += chunk_no_discussion
        total_transient_errors += chunk_transient

        log(
            f"[Phase 0 chunk {chunk_idx}/{len(chunks)}] Sliced {len(ready_papers)} Discussion(s); "
            f"no_full_text={chunk_no_full_text}, no_discussion={chunk_no_discussion}, "
            f"transient_error={chunk_transient} (not recorded)"
        )

        batches = [ready_papers[i:i + MINE_BATCH_SIZE] for i in range(0, len(ready_papers), MINE_BATCH_SIZE)]

        async def _mine_batch(batch_info: tuple[int, list[dict]]) -> dict:
            idx, batch = batch_info
            async with agent_sem:
                return await agent(
                    _DM_MOD.build_dirk_discussion_batch_prompt(batch),
                    schema=_DM_MOD.BATCH_SCHEMA,
                    role=f"Dirk Discussion Miner batch {idx + 1}/{len(batches)}",
                    workspace="inherit",
                    model=DIRK_MODEL,
                )

        batch_outputs = await parallel(list(enumerate(batches)), _mine_batch) if batches else []
        total_batches_run += len(batches)

        verified_outcomes, batch_stats = _DM_MOD.verify_and_collect_batch_outcomes(ready_papers, batch_outputs)
        chunk_outcomes.extend(verified_outcomes)

        total_papers_with_questions += batch_stats["papers_with_questions"]
        total_papers_no_questions += batch_stats["papers_no_questions"]
        total_dropped_non_verbatim += batch_stats["dropped_non_verbatim"]

        if chunk_outcomes:
            try:
                rec_res = _DM_MOD.record_chunk_outcomes(chunk_outcomes, repo_root=REPO, dry_run=DRY_RUN)
                n_rec = len(rec_res.get("recorded") or [])
                total_questions_recorded += n_rec
                if rec_res.get("pushed"):
                    commits_pushed += 1
                    if rec_res.get("pushed_sha"):
                        pushed_shas.append(rec_res["pushed_sha"])
                log(
                    f"[Phase 0 chunk {chunk_idx}/{len(chunks)}] Committed batch: "
                    f"papers={len(chunk_outcomes)}, recorded={n_rec}, "
                    f"pushed={rec_res.get('pushed', False)}, sha={rec_res.get('pushed_sha')}"
                )
            except Exception as exc:
                log(f"WARNING: [Phase 0 chunk {chunk_idx}/{len(chunks)}] Failed to record batch: {exc}")

    return {
        "unmined_checked": len(unmined),
        "chunks_processed": len(chunks),
        "discussions_sliced": total_discussions_sliced,
        "skipped_no_full_text": total_skipped_no_full_text,
        "skipped_no_discussion": total_skipped_no_discussion,
        "transient_errors_unrecorded": total_transient_errors,
        "batches_run": total_batches_run,
        "papers_with_questions": total_papers_with_questions,
        "papers_no_questions": total_papers_no_questions,
        "questions_recorded": total_questions_recorded,
        "quotes_dropped_non_verbatim": total_dropped_non_verbatim,
        "commits_pushed": commits_pushed,
        "pushed_shas": pushed_shas,
    }


def _strip_at_handles(text: str) -> str:
    """Remove leading '@' before handles so GitHub never sends mention emails."""
    return re.sub(r"@([A-Za-z0-9_-]+)", r"\1", text or "")


def _find_accepted_assertion_meta(assertion_id: str) -> tuple[str | None, str | None]:
    """Locate `assertions/accepted/<verdict>/<assertion_id>.json` on origin/main and return `(verdict, rel_path)`."""
    if not assertion_id:
        return None, None
    res = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "origin/main", "assertions/accepted"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return None, None
    target_name = f"/{assertion_id}.json"
    for path in res.stdout.splitlines():
        if path.endswith(target_name):
            parts = path.split("/")
            verdict = parts[2] if len(parts) >= 4 else None
            return verdict, path
    return None, None


def _notify_and_close_question_issue(item: dict, res: dict) -> dict:
    """Best-effort, non-fatal `[Graude] STATUS:` comment + close on originating `[QUESTION]` GitHub issue."""
    issue_num = item.get("github_issue")
    aid = res.get("final_assertion_id")
    outcome: dict = {
        "question_id": item.get("question_id"),
        "github_issue": issue_num,
        "assertion_id": aid,
        "commented": False,
        "closed": False,
        "error": None,
    }
    if not isinstance(issue_num, int) or isinstance(issue_num, bool) or issue_num < 1 or not aid:
        return outcome

    try:
        verdict, rel_path = _find_accepted_assertion_meta(aid)
        if not verdict:
            rev = (res.get("stages") or {}).get("stan_revise") or {}
            prop = (res.get("stages") or {}).get("stan_propose") or {}
            verdict = rev.get("verdict") or prop.get("verdict") or "accepted"
        if not rel_path:
            rel_path = f"assertions/accepted/{verdict}/{aid}.json"

        url = f"https://github.com/gwaybio/nf1-swarm/blob/main/{rel_path}"
        question_clean = _strip_at_handles(str(item.get("question") or "").strip())
        contrib_name = _strip_at_handles(str(item.get("contributor_name") or "").strip())
        contrib_creds = _strip_at_handles(str(item.get("contributor_credentials") or "").strip())

        lines = [
            f"[Graude] STATUS: Curated Assertion `{aid}` accepted (verdict: `{verdict}`).",
            "",
            f"- **Question:** {question_clean}",
            f"- **Assertion:** [`{rel_path}`]({url})",
            f"- **Verdict:** `{verdict}`",
        ]
        if contrib_name and contrib_creds:
            lines.extend(["", f"Thank you to {contrib_name} ({contrib_creds}) for contributing this question!"])
        elif contrib_name:
            lines.extend(["", f"Thank you to {contrib_name} for contributing this question!"])
        elif contrib_creds:
            lines.extend(["", f"Thank you ({contrib_creds}) for contributing this question!"])
        comment_body = _strip_at_handles("\n".join(lines) + "\n")

        with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as tf:
            tf.write(comment_body)
            tf_path = tf.name
        try:
            c_proc = subprocess.run(
                ["gh", "issue", "comment", str(issue_num), "--body-file", tf_path],
                cwd=REPO,
                capture_output=True,
                text=True,
                check=False,
            )
            outcome["commented"] = c_proc.returncode == 0
            if c_proc.returncode != 0:
                outcome["error"] = f"comment failed (rc={c_proc.returncode}): {c_proc.stderr.strip()}"
                log(f"WARNING: Failed to comment on GitHub issue #{issue_num} for {aid}: {outcome['error']}")
                return outcome
        finally:
            Path(tf_path).unlink(missing_ok=True)

        cl_proc = subprocess.run(
            ["gh", "issue", "close", str(issue_num), "--reason", "completed"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        outcome["closed"] = cl_proc.returncode == 0
        if cl_proc.returncode != 0:
            outcome["error"] = f"close failed (rc={cl_proc.returncode}): {cl_proc.stderr.strip()}"
            log(f"WARNING: Failed to close GitHub issue #{issue_num} for {aid}: {outcome['error']}")
        else:
            log(f"Notified and closed GitHub issue #{issue_num} with curated Assertion {aid} ({verdict}).")
    except Exception as exc:
        outcome["error"] = f"{type(exc).__name__}: {exc}"
        log(f"WARNING: Best-effort GitHub issue update failed for #{issue_num} ({aid}): {outcome['error']}")
    return outcome


# ── Main workflow ─────────────────────────────────────────────────────────────
phase("Initialize")
RUN_ID = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
STARTED_AT = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)

dirk_mining_summary: dict | None = None
if MINE_PAPERS > 0 and not DRY_RUN:
    phase(f"Phase 0: Dirk Closed-Paper Discussion Mining ({MINE_PAPERS} papers)")
    dirk_mining_summary = await run_dirk_discussion_mining()
    log(
        f"Phase 0 Dirk mining finished: checked={dirk_mining_summary['unmined_checked']}, "
        f"discussions_sliced={dirk_mining_summary['discussions_sliced']}, "
        f"questions_recorded={dirk_mining_summary['questions_recorded']}, "
        f"commits_pushed={dirk_mining_summary['commits_pushed']}"
    )
    subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)

github_ingest_result: dict | None = None
if INGEST_GITHUB_QUESTIONS and not DRY_RUN:
    phase("Phase 0b: Ingest GitHub [QUESTION] Issues")
    ing_proc = subprocess.run(
        [
            "uv",
            "run",
            "python",
            str(REPO / "scripts" / "question_queue.py"),
            "ingest-issues",
            "--push",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    if ing_proc.returncode == 0 and ing_proc.stdout.strip():
        try:
            github_ingest_result = json.loads(ing_proc.stdout)
            log(
                f"Ingested {len(github_ingest_result.get('ingested') or [])} GitHub [QUESTION] issue(s) "
                f"(duplicates={len(github_ingest_result.get('duplicates') or [])}, "
                f"pushed={github_ingest_result.get('pushed')}, sha={github_ingest_result.get('pushed_sha')})"
            )
        except json.JSONDecodeError:
            log("Ingested GitHub [QUESTION] issues")
    else:
        log(f"WARNING: question_queue.py ingest-issues failed (rc={ing_proc.returncode}): {ing_proc.stderr.strip()}")
    subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)

otto_qc_result: dict | None = None
_initial_rows = _read_backlog_rows_from_git()
_raw_rows = [r for r in _initial_rows if r.get("status") == "raw"]
if RUN_OTTO_QC and not DRY_RUN and _raw_rows:
    phase(f"Otto Question QC ({len(_raw_rows)} raw questions)")
    log(f"Found {len(_raw_rows)} raw question(s) in origin/main:questions/backlog.jsonl; running Otto QC first...")
    otto_qc_result = await run_otto_question_qc(len(_raw_rows))
    log(f"Otto QC finished: {otto_qc_result.get('summary', otto_qc_result.get('status'))}")
    subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)

CORPUS_COMMIT = git_rev_parse("origin/main")

# Load ready questions directly from origin/main (skipping already-asserted questions unless explicitly requested)
_fresh_rows = _read_backlog_rows_from_git()
if EXPLICIT_QUESTION_IDS:
    _by_id = {str(r.get("question_id")): r for r in _fresh_rows if r.get("question_id")}
    selected_questions = [_by_id[q] for q in EXPLICIT_QUESTION_IDS if q in _by_id]
    missing_ids = [q for q in EXPLICIT_QUESTION_IDS if q not in _by_id]
else:
    _already_asserted = _accepted_assertion_questions_from_git()
    _ready = [
        r for r in _fresh_rows
        if r.get("status") == "ready"
        and not r.get("assertion_id")
        and " ".join(str(r.get("question") or "").lower().split()) not in _already_asserted
    ]
    _ready.sort(
        key=lambda r: (
            -(int(r["corpus_claim_count"]) if isinstance(r.get("corpus_claim_count"), int) else -1),
            -(int(r["corpus_pmid_count"]) if isinstance(r.get("corpus_pmid_count"), int) else -1),
            str(r.get("question_id") or ""),
        )
    )
    selected_questions = _ready[:MAX_QUESTIONS]
    missing_ids = []
if missing_ids:
    log(f"WARNING: Requested question_id(s) not found in {BACKLOG_PATH}: {missing_ids}")

log(
    f"Starting NF1 Assertion pipeline: run_id={RUN_ID}, corpus_commit={CORPUS_COMMIT[:10]}, "
    f"selected={len(selected_questions)}/{MAX_QUESTIONS}, concurrency={CONCURRENCY}, "
    f"include_archie={INCLUDE_ARCHIE}, include_rey_tiebreaker={INCLUDE_REY_TIEBREAKER}, "
    f"models={{stan={STAN_MODEL}, agnes={AGNES_MODEL}, archie={ARCHIE_MODEL}, rey={REY_MODEL}}}, "
    f"dry_run={DRY_RUN}"
)

all_results: list[dict] = []
warm_cache_info: dict | None = None
backlog_links_result: dict | None = None
github_issue_notifications: list[dict] = []
SCRATCH_DIR = Path(f"/tmp/nf1_assertions_{RUN_ID}")

if DRY_RUN:
    phase("Dry run")
    for idx, q in enumerate(selected_questions, start=1):
        rec = {
            "question_id": q["question_id"],
            "question": q["question"],
            "corpus_claim_count": q.get("corpus_claim_count"),
            "corpus_pmid_count": q.get("corpus_pmid_count"),
            "final_status": "dry_run",
        }
        all_results.append(rec)
        log(
            f"  [dry-run {idx}/{len(selected_questions)}] {q['question_id']} "
            f"(claims={q.get('corpus_claim_count')}, pmids={q.get('corpus_pmid_count')}): {q['question']}"
        )
elif selected_questions:
    # Pre-warm the group_claims.py search index cache ONCE before spawning parallel slots
    warm_proc = subprocess.run(
        ["uv", "run", "python", str(REPO / "scripts" / "group_claims.py"), "search", "--rev", CORPUS_COMMIT, "--warm-cache"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    if warm_proc.returncode == 0 and warm_proc.stdout.strip():
        try:
            warm_cache_info = json.loads(warm_proc.stdout)
            log(
                f"Warmed group_claims search cache for {CORPUS_COMMIT[:10]}: "
                f"hit={warm_cache_info.get('cache_hit')}, claims={warm_cache_info.get('claims_indexed')}, "
                f"wall={warm_cache_info.get('wall_seconds')}s"
            )
        except json.JSONDecodeError:
            log(f"Warmed group_claims search cache for {CORPUS_COMMIT[:10]}")
    else:
        log(f"WARNING: group_claims --warm-cache failed (rc={warm_proc.returncode}): {warm_proc.stderr.strip()}")

    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    try:
        worker_count = min(CONCURRENCY, len(selected_questions))
        phase(f"Assertion Pool ({worker_count} slots, {len(selected_questions)} questions)")

        _queue = list(selected_questions)
        _queue_lock = asyncio.Lock()

        async def worker_slot(slot_idx: int) -> int:
            processed = 0
            while True:
                async with _queue_lock:
                    if not _queue:
                        return processed
                    item = _queue.pop(0)
                qid = item["question_id"]
                log(f"[slot {slot_idx + 1}] Dispatching {qid}: {item['question'][:100]}")
                res = await process_one_question(item, corpus_commit=CORPUS_COMMIT, scratch_dir=SCRATCH_DIR)
                all_results.append(res)
                processed += 1
                log(
                    f"[slot {slot_idx + 1}] Finished {qid}: status={res['final_status']}, "
                    f"pending={res.get('pending_id')}, final_id={res.get('final_assertion_id')}"
                )

        await parallel(list(range(worker_count)), worker_slot)

        accepted_links = {
            r["question_id"]: r["final_assertion_id"]
            for r in all_results
            if r["final_status"] in ("accepted", "rey_accept")
            and r.get("question_id")
            and r.get("final_assertion_id")
        }
        if accepted_links:
            links_file = SCRATCH_DIR / "accepted_links.json"
            links_file.write_text(json.dumps(accepted_links, indent=2), encoding="utf-8")
            link_proc = subprocess.run(
                [
                    "uv",
                    "run",
                    "python",
                    str(REPO / "scripts" / "question_queue.py"),
                    "link-assertions",
                    "--input",
                    str(links_file),
                    "--push",
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
                check=False,
            )
            if link_proc.returncode == 0 and link_proc.stdout.strip():
                try:
                    backlog_links_result = json.loads(link_proc.stdout)
                    log(
                        f"Linked {len(backlog_links_result.get('updated') or {})} accepted assertion(s) "
                        f"to questions/backlog.jsonl (pushed={backlog_links_result.get('pushed')}, "
                        f"sha={backlog_links_result.get('pushed_sha')})"
                    )
                except json.JSONDecodeError:
                    log("Linked accepted assertions to questions/backlog.jsonl")
            else:
                log(f"WARNING: question_queue.py link-assertions failed (rc={link_proc.returncode}): {link_proc.stderr.strip()}")

        # Best-effort GitHub [QUESTION] issue comment + close for accepted Assertions with github_issue
        _selected_by_qid = {str(q.get("question_id")): q for q in selected_questions if q.get("question_id")}
        _accepted_with_issue = [
            (_selected_by_qid[r["question_id"]], r)
            for r in all_results
            if r["final_status"] in ("accepted", "rey_accept")
            and r.get("final_assertion_id")
            and r.get("question_id") in _selected_by_qid
            and isinstance(_selected_by_qid[r["question_id"]].get("github_issue"), int)
            and not isinstance(_selected_by_qid[r["question_id"]].get("github_issue"), bool)
        ]
        if _accepted_with_issue:
            subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)
            for q_item, a_res in _accepted_with_issue:
                github_issue_notifications.append(_notify_and_close_question_issue(q_item, a_res))
    finally:
        shutil.rmtree(SCRATCH_DIR, ignore_errors=True)
else:
    log("No matching ready questions found in questions/backlog.jsonl.")

phase("Summary")
subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)
END_SHA = git_rev_parse("origin/main", short=True)
FINISHED_AT = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

summary = {
    "run_id": RUN_ID,
    "started_at": STARTED_AT,
    "finished_at": FINISHED_AT,
    "corpus_commit": CORPUS_COMMIT,
    "end_sha": END_SHA,
    "args": {
        "mine_papers": MINE_PAPERS,
        "random_sample": RANDOM_SAMPLE,
        "random_seed": RANDOM_SEED,
        "mine_batch_size": MINE_BATCH_SIZE,
        "mine_chunk_size": MINE_CHUNK_SIZE,
        "fetch_concurrency": FETCH_CONCURRENCY,
        "fetch_delay": FETCH_DELAY,
        "dirk_model": DIRK_MODEL,
        "ingest_github_questions": INGEST_GITHUB_QUESTIONS,
        "max_questions": MAX_QUESTIONS,
        "concurrency": CONCURRENCY,
        "question_ids": EXPLICIT_QUESTION_IDS,
        "run_otto_qc": RUN_OTTO_QC,
        "include_archie": INCLUDE_ARCHIE,
        "include_rey_tiebreaker": INCLUDE_REY_TIEBREAKER,
        "otto_model": OTTO_MODEL,
        "stan_model": STAN_MODEL,
        "agnes_model": AGNES_MODEL,
        "archie_model": ARCHIE_MODEL,
        "rey_model": REY_MODEL,
        "dry_run": DRY_RUN,
    },
    "dirk_mining": dirk_mining_summary,
    "github_question_ingest": github_ingest_result,
    "otto_qc": otto_qc_result,
    "warm_cache": warm_cache_info,
    "backlog_links": backlog_links_result,
    "github_issue_notifications": github_issue_notifications,
    "missing_question_ids": missing_ids,
    "questions_attempted": len(all_results),
    "accepted_ids": [r["final_assertion_id"] for r in all_results if r["final_status"] in ("accepted", "rey_accept") and r.get("final_assertion_id")],
    "rejected_ids": [r["final_assertion_id"] for r in all_results if r["final_status"] in ("rejected", "rey_reject") and r.get("final_assertion_id")],
    "held_or_blocked": [
        {"question_id": r["question_id"], "pending_id": r.get("pending_id"), "final_status": r["final_status"]}
        for r in all_results
        if r["final_status"] not in ("accepted", "rejected", "rey_accept", "rey_reject", "dry_run")
    ],
    "results": all_results,
}

print(json.dumps(summary, indent=2, ensure_ascii=False))
