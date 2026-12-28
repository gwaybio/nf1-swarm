"""Antigravity `run_workflow` script: hands-off multi-paper NF1 claim extraction pipeline.

Runs waves of `Dirk -> Otto -> [Archie] -> Rey` up to `max_papers` without bloating
any coordinator context window and WITHOUT touching the LadybugDB knowledge graph (Kim is
never invoked; live graph writes remain held per issue #180).

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/claim_pipeline.py",
        Description="Run NF1 claim pipeline (Dirk -> Otto -> [Archie] -> Rey)",
        Args={
            "max_papers": 3,              # smoke test: 3; unattended run: 100
            "concurrency": 3,             # parallel papers per wave (3-4 recommended)
            "oa_only": True,              # only dispatch PMC/ready/local-PDF OA papers
            "queue_oa_only": False,       # False -> open [DIRK] issues for both OA and paywalled cited primaries
            "primary_only": False,        # set True to skip review/guideline issues
            "auto_queue_cited": True,     # dedup & open [DIRK] issues for newly cited primaries
            "auto_queue_questions": True,  # default-on H7b: mine Discussion open_questions into questions/backlog.jsonl + questions/mined_papers.csv on first read (0 GitHub API calls)
            "max_new_issues_per_paper": 20,
            "include_archie": True,       # auto-verify flagged errata / quote disputes
            "model_config": "",           # optional YAML path (defaults to scripts/workflows/stage_models.yaml)
            "dirk_model": "",             # optional per-stage override: inherit | pro | flash | flash_lite
            "otto_model": "",
            "archie_model": "",
            "rey_model": "",
            "issues": [],                 # optional explicit issue numbers, e.g. [192, 193, 194]
            "dry_run": False,             # True -> list ready queue without spawning agents
        },
    )
"""
import asyncio
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")
QUEUE_CLI = REPO / "scripts" / "claim_pipeline_queue.py"
QUESTION_QUEUE_CLI = REPO / "scripts" / "question_queue.py"

MAX_PAPERS = int(args.get("max_papers", 100))
CONCURRENCY = max(1, int(args.get("concurrency", 3)))
OA_ONLY = bool(args.get("oa_only", True))
QUEUE_OA_ONLY = bool(args.get("queue_oa_only", False))
PRIMARY_ONLY = bool(args.get("primary_only", False))
AUTO_QUEUE_CITED = bool(args.get("auto_queue_cited", True))
AUTO_QUEUE_QUESTIONS = bool(args.get("auto_queue_questions", True))
MAX_NEW_PER_PAPER = int(args.get("max_new_issues_per_paper", 20))
MAX_NEW_QUESTIONS_PER_PAPER = int(args.get("max_new_questions_per_paper", 5))
INCLUDE_ARCHIE = bool(args.get("include_archie", True))
EXPLICIT_ISSUES = [int(x) for x in args.get("issues", [])]
DRY_RUN = bool(args.get("dry_run", False))
LOG_RUN = bool(args.get("log_run", True))

_MC_PATH = REPO / "scripts" / "workflows" / "model_config.py"
_MC_SPEC = importlib.util.spec_from_file_location("nf1_stage_model_config", _MC_PATH)
_MC_MOD = importlib.util.module_from_spec(_MC_SPEC)
_MC_SPEC.loader.exec_module(_MC_MOD)

_PR_PATH = REPO / "scripts" / "workflows" / "paper_runner.py"
_PR_SPEC = importlib.util.spec_from_file_location("nf1_paper_runner", _PR_PATH)
_PR_MOD = importlib.util.module_from_spec(_PR_SPEC)
sys.modules[_PR_SPEC.name] = _PR_MOD
_PR_SPEC.loader.exec_module(_PR_MOD)

_CPQ_SPEC = importlib.util.spec_from_file_location("nf1_claim_pipeline_queue", QUEUE_CLI)
_CPQ_MOD = importlib.util.module_from_spec(_CPQ_SPEC)
sys.modules[_CPQ_SPEC.name] = _CPQ_MOD
_CPQ_SPEC.loader.exec_module(_CPQ_MOD)

_MODEL_CONFIG_ARG = str(args.get("model_config") or "").strip()
MODEL_CONFIG_PATH = (
    (Path(_MODEL_CONFIG_ARG) if Path(_MODEL_CONFIG_ARG).is_absolute() else REPO / _MODEL_CONFIG_ARG)
    if _MODEL_CONFIG_ARG
    else REPO / "scripts" / "workflows" / "stage_models.yaml"
)
STAGE_MODELS = _MC_MOD.load_stage_models(MODEL_CONFIG_PATH, overrides=args)
DIRK_MODEL = STAGE_MODELS["dirk"]
OTTO_MODEL = STAGE_MODELS["otto"]
ARCHIE_MODEL = STAGE_MODELS["archie"]
REY_MODEL = STAGE_MODELS["rey"]


def git_rev_parse(ref: str) -> str:
    res = subprocess.run(["git", "rev-parse", "--short", ref], cwd=REPO, capture_output=True, text=True, check=False)
    return res.stdout.strip() or "unknown"


def detect_coordinator_model() -> str:
    """Best-effort read of the calling conversation's active model from its transcript."""
    cid = globals().get("CONVERSATION_ID")
    if not cid:
        return "unknown"
    tr = Path.home() / ".gemini" / "antigravity" / "brain" / str(cid) / ".system_generated" / "logs" / "transcript.jsonl"
    if not tr.is_file():
        return "unknown"
    try:
        for line in reversed(tr.read_text(encoding="utf-8", errors="replace").splitlines()):
            if '"model"' in line:
                m = json.loads(line).get("model")
                if m:
                    return str(m)
    except Exception:
        pass
    return "unknown"


COORDINATOR_MODEL = detect_coordinator_model()


RUN_ID = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
STARTED_AT = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
subprocess.run(["git", "fetch", "origin", "main"], cwd=REPO, capture_output=True, text=True, check=False)
START_SHA = git_rev_parse("origin/main")


def run_queue_cli(*cli_args: str) -> dict | list:
    cmd = ["uv", "run", "python", str(QUEUE_CLI), "--repo-root", str(REPO), *cli_args]
    res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def run_question_queue_cli(*cli_args: str) -> dict | list:
    cmd = ["uv", "run", "python", str(QUESTION_QUEUE_CLI), "--repo-root", str(REPO), *cli_args]
    res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def post_issue_comment(issue_num: int, agent_name: str, body: str) -> None:
    """Deterministically post an `[AgentName] STATUS:` comment with zero `@` handles."""
    clean = re.sub(r"@([A-Za-z0-9_-]+)", r"\1", (body or "").strip())
    if not clean:
        return
    if not clean.startswith(f"[{agent_name}]"):
        clean = f"[{agent_name}] STATUS: {clean}"
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as tf:
        tf.write(clean + "\n")
        path = tf.name
    try:
        res = subprocess.run(
            ["gh", "issue", "comment", str(issue_num), "--repo", "gwaybio/nf1-swarm", "--body-file", path],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            log(f"WARNING: gh issue comment #{issue_num} ({agent_name}) failed: {res.stderr.strip()[:200]}")
    finally:
        Path(path).unlink(missing_ok=True)


def prefetch_paper_text(pmid: str) -> str | None:
    """Pre-fetch PubMed/PMC full text into a temp file so Dirk skips fetcher.py turns."""
    out_path = Path(tempfile.gettempdir()) / f"nf1_prefetch_PMID_{pmid}_{uuid.uuid4().hex[:6]}.txt"
    code = (
        "import sys; from pathlib import Path; from literature.fetcher import PaperFetcher; "
        "p = PaperFetcher().fetch(sys.argv[1]); "
        "text = p.full_text or p.abstract or ''; "
        "pdate = getattr(p, 'pub_date', '') or ''; "
        "header = f'TITLE: {p.title}\\nAUTHORS: {p.authors}\\nJOURNAL: {p.journal}\\nYEAR: {p.year}\\n"
        "PMID: {p.pmid}\\nPMCID: {p.pmcid}\\nDOI: {p.doi}\\nSOURCE_DATE: {pdate}\\n"
        "HAS_FULL_TEXT: {bool(p.full_text)}\\n\\nABSTRACT:\\n{p.abstract}\\n\\nFULL_TEXT:\\n{text}'; "
        "Path(sys.argv[2]).write_text(header, encoding='utf-8')"
    )
    try:
        res = subprocess.run(
            ["uv", "run", "--project", str(REPO), "python", "-c", code, str(pmid), str(out_path)],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if res.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 200:
            return str(out_path)
    except Exception:
        pass
    out_path.unlink(missing_ok=True)
    return None


DIRK_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ok", "blocked", "skipped"]},
        "issue_number": {"type": "integer"},
        "pmid": {"type": "string"},
        "commit_sha": {"type": "string"},
        "primary_pending_ids": {"type": "array", "items": {"type": "string"}},
        "secondary_pending_ids": {"type": "array", "items": {"type": "string"}},
        "cited_primary_pmids": {"type": "array", "items": {"type": "string"}},
        "open_questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "discussion_quote": {"type": ["string", "null"]},
                    "source_year": {"type": ["integer", "null"]},
                },
                "required": ["question", "discussion_quote"],
            },
        },
        "needs_archie": {"type": "boolean"},
        "archie_reason": {"type": "string"},
        "summary": {"type": "string"},
    },
    "required": [
        "status", "issue_number", "pmid", "commit_sha",
        "primary_pending_ids", "secondary_pending_ids",
        "cited_primary_pmids", "needs_archie", "archie_reason", "summary",
    ],
}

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
        "supported_ids": {"type": "array", "items": {"type": "string"}},
        "contradicted_ids": {"type": "array", "items": {"type": "string"}},
        "blocked_ids": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["status", "supported_ids", "contradicted_ids", "blocked_ids", "summary"],
}

_gate_spec = importlib.util.spec_from_file_location("review_gate", REPO / "scripts/check_review_batch.py")
if _gate_spec is None or _gate_spec.loader is None:
    raise ImportError("Cannot load review gate")
gate = importlib.util.module_from_spec(_gate_spec)
_gate_spec.loader.exec_module(gate)

REY_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ok", "blocked", "skipped"]},
        "commit_sha": {"type": "string"},
        "accepted_ids": {"type": "array", "items": {"type": "string"}},
        "rejected_ids": {"type": "array", "items": {"type": "string"}},
        "dispositions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "id": {"type": "string"},
                "decision": {"type": "string", "enum": ["accept", "reject", "hold"]},
                "reason": {"type": "string"},
            },
            "required": ["id", "decision", "reason"],
        }},
        "summary": {"type": "string"},
    },
    "required": ["status", "commit_sha", "accepted_ids", "rejected_ids", "summary", "dispositions"],
}


PAPER_RUNNER_CFG = _PR_MOD.PaperRunnerConfig(
    repo=REPO,
    queue_cli=QUEUE_CLI,
    include_archie=INCLUDE_ARCHIE,
    auto_queue_questions=AUTO_QUEUE_QUESTIONS,
    dirk_schema=DIRK_SCHEMA,
    otto_schema=OTTO_SCHEMA,
    archie_schema=ARCHIE_SCHEMA,
    rey_schema=REY_SCHEMA,
    dirk_model=DIRK_MODEL,
    otto_model=OTTO_MODEL,
    archie_model=ARCHIE_MODEL,
    rey_model=REY_MODEL,
)


async def process_one_paper(item: dict) -> dict:
    return await _PR_MOD.process_one_paper(
        item,
        cfg=PAPER_RUNNER_CFG,
        agent=agent,
        gate=gate,
        prefetch_paper_text=prefetch_paper_text,
        post_issue_comment=post_issue_comment,
        log=log,
    )


# ── Main continuous worker pool ────────────────────────────────────────────────
phase("Initialize")
log(
    f"Starting NF1 claim pipeline (sliding worker pool): max_papers={MAX_PAPERS}, concurrency={CONCURRENCY}, "
    f"oa_only={OA_ONLY}, auto_queue_cited={AUTO_QUEUE_CITED}, auto_queue_questions={AUTO_QUEUE_QUESTIONS}, dry_run={DRY_RUN}, "
    f"models={STAGE_MODELS}, stop_after=rey (no Kim/graph)"
)

_ISSUES_CACHE_PATH: Path | None = None
try:
    _cache_res = subprocess.run(
        [
            "gh", "issue", "list",
            "--state", "all",
            "--limit", "10000",
            "--json", "number,title,state,labels,body,url",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    _cache_file = Path(tempfile.gettempdir()) / f"nf1_issues_cache_{RUN_ID}.json"
    _cache_file.write_text(_cache_res.stdout, encoding="utf-8")
    _ISSUES_CACHE_PATH = _cache_file
    log(f"Cached {len(json.loads(_cache_res.stdout))} GitHub issues to {_ISSUES_CACHE_PATH}")
except Exception as exc:
    log(f"WARNING: Could not pre-cache GitHub issues ({exc}); falling back to live gh calls.")

attempted_issues: set[int] = set()
seen_pmids: set[str] = set()
pending_queue: list[dict] = []
all_results: list[dict] = []
total_queued_issues: list[dict] = []
total_queued_questions: list[dict] = []
dispatched_count = 0


def _normalize_pmid(raw: str | None) -> str:
    s = str(raw or "").strip()
    if s.upper().startswith("PMID:"):
        s = s[5:].strip()
    return s


def filter_fresh_candidates(
    raw: list[dict],
    *,
    attempted_issues: set[int],
    seen_pmids: set[str],
    pending_queue: list[dict],
    limit: int,
) -> list[dict]:
    """Return up to `limit` candidates not already attempted/queued by issue number or normalized PMID."""
    queued_nums = {c["issue_number"] for c in pending_queue}
    queued_pmids = {p for c in pending_queue if (p := _normalize_pmid(c.get("pmid")))}
    fresh: list[dict] = []
    for c in raw:
        if len(fresh) >= limit:
            break
        num = c["issue_number"]
        pmid = _normalize_pmid(c.get("pmid"))
        if num in attempted_issues or num in queued_nums:
            continue
        if pmid and (pmid in seen_pmids or pmid in queued_pmids):
            continue
        queued_nums.add(num)
        if pmid:
            queued_pmids.add(pmid)
        fresh.append(c)
    return fresh


def refill_queue() -> None:
    """Fetch additional ready [DIRK] issues into pending_queue without duplicating attempted issues or PMIDs."""
    remaining = MAX_PAPERS - dispatched_count
    if remaining <= 0:
        return
    fetch_batch = min(remaining, max(CONCURRENCY * 4, 60))
    list_args = ["list-ready", "--limit", str(len(attempted_issues) + fetch_batch)]
    if not OA_ONLY:
        list_args.append("--include-non-oa")
    if PRIMARY_ONLY:
        list_args.append("--primary-only")
    if EXPLICIT_ISSUES:
        list_args.extend(["--issues", *[str(i) for i in EXPLICIT_ISSUES]])
    if _ISSUES_CACHE_PATH is not None and _ISSUES_CACHE_PATH.is_file():
        list_args.extend(["--issues-json", str(_ISSUES_CACHE_PATH)])

    raw = None
    for attempt in range(2):
        try:
            raw = run_queue_cli(*list_args)
            break
        except Exception as exc:
            log(f"WARNING: list-ready failed (attempt {attempt + 1}/2): {exc}")
    if not raw:
        return

    fresh = filter_fresh_candidates(
        raw,
        attempted_issues=attempted_issues,
        seen_pmids=seen_pmids,
        pending_queue=pending_queue,
        limit=remaining,
    )
    pending_queue.extend(fresh)


def pop_next_candidate() -> dict | None:
    """Return the next unattempted paper up to MAX_PAPERS, refilling from list-ready when empty."""
    global dispatched_count
    while dispatched_count < MAX_PAPERS:
        if not pending_queue:
            refill_queue()
        if not pending_queue:
            return None
        item = pending_queue.pop(0)
        pmid = _normalize_pmid(item.get("pmid"))
        if item["issue_number"] in attempted_issues or (pmid and pmid in seen_pmids):
            continue
        attempted_issues.add(item["issue_number"])
        if pmid:
            seen_pmids.add(pmid)
        dispatched_count += 1
        return item
    return None


def maybe_auto_queue(r: dict) -> None:
    if not (AUTO_QUEUE_CITED and r.get("cited_primary_pmids")):
        return
    q_args = [
        "queue-cited",
        "--source-issue", str(r["issue_number"]),
        "--max-new", str(MAX_NEW_PER_PAPER),
        "--pmids", *r["cited_primary_pmids"],
    ]
    if QUEUE_OA_ONLY:
        q_args.append("--oa-only")
    if _ISSUES_CACHE_PATH is not None and _ISSUES_CACHE_PATH.is_file():
        q_args.extend(["--issues-json", str(_ISSUES_CACHE_PATH)])
    try:
        q_res = run_queue_cli(*q_args)
        created = q_res.get("created", [])
        total_queued_issues.extend(created)
        log(
            f"  Auto-queue from #{r['issue_number']}: "
            f"{len(created)} new issues opened, {len(q_res.get('duplicates', []))} duplicates skipped"
        )
    except Exception as exc:
        log(f"  WARNING: Auto-queue from #{r['issue_number']} failed (continuing): {exc}")


def maybe_auto_queue_questions(r: dict) -> None:
    """Record Discussion-mined open_questions and mined-paper ledger status git-natively (0 GitHub API calls)."""
    if not AUTO_QUEUE_QUESTIONS:
        return
    open_questions = r.get("open_questions") or []
    dirk_ok = (r.get("stages", {}).get("dirk") or {}).get("status") == "ok"
    if not open_questions and not dirk_ok:
        return
    q_input_path: str | None = None
    try:
        cli_args = [
            "record-mined",
            "--source-pmid", str(r["pmid"]),
            "--push",
        ]
        if open_questions:
            with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
                json.dump(open_questions, tf, ensure_ascii=False)
                q_input_path = tf.name
            cli_args.extend(["--input", q_input_path])
        else:
            cli_args.extend(["--status", "no_questions"])
        if r.get("issue_number") is not None:
            cli_args.extend(["--source-issue", str(r["issue_number"])])
        rec_res = run_question_queue_cli(*cli_args)
        recorded = rec_res.get("recorded", []) if isinstance(rec_res, dict) else []
        sha = rec_res.get("pushed_sha") if isinstance(rec_res, dict) else None
        sha_note = f", commit {sha[:7]}" if sha else ""
        if recorded:
            total_queued_questions.extend(recorded)
            log(
                f"  Recorded {len(recorded)} mined question(s) from #{r['issue_number']} "
                f"into questions/backlog.jsonl (git-native{sha_note}, 0 GitHub issues opened)"
            )
        elif isinstance(rec_res, dict) and rec_res.get("pushed"):
            st_label = (
                rec_res["ledger_updates"][0]["status"]
                if rec_res.get("ledger_updates")
                else "no_questions"
            )
            log(
                f"  Logged #{r['issue_number']} (PMID:{r['pmid']}) in questions/mined_papers.csv "
                f"(status={st_label}{sha_note}, 0 GitHub issues opened)"
            )
    except Exception as exc:
        log(f"  WARNING: Recording mined questions from #{r['issue_number']} failed (continuing): {exc}")
    finally:
        if q_input_path is not None:
            Path(q_input_path).unlink(missing_ok=True)


def maybe_label_needs_pdf_issue(r: dict) -> None:
    """Best-effort apply `needs-pdf` label when Dirk is blocked by unavailable full text/abstract."""
    if r.get("final_status") != "dirk_blocked":
        return
    dirk_summary = (r.get("stages", {}).get("dirk") or {}).get("summary", "")
    if not _CPQ_MOD.is_needs_pdf_block_summary(dirk_summary):
        return
    labeled = _CPQ_MOD.maybe_label_needs_pdf(
        int(r["issue_number"]),
        dirk_summary,
        repo_root=REPO,
        final_status=r["final_status"],
    )
    if labeled:
        log(f"  Applied `needs-pdf` label to #{r['issue_number']} (Dirk blocked: unavailable full text/abstract).")
    else:
        log(f"  WARNING: Could not apply `needs-pdf` label to #{r['issue_number']} (continuing).")


if DRY_RUN:
    phase("Dry run")
    while True:
        item = pop_next_candidate()
        if item is None:
            break
        all_results.append({"issue_number": item["issue_number"], "pmid": item["pmid"], "final_status": "dry_run"})
        log(f"  [dry-run {len(all_results)}/{MAX_PAPERS}] #{item['issue_number']} (PMID:{item['pmid']})")
else:
    worker_count = min(CONCURRENCY, MAX_PAPERS)
    phase(f"Worker Pool ({worker_count} slots, up to {MAX_PAPERS} papers)")

    _queue_lock = asyncio.Lock()
    _auto_queue_lock = asyncio.Lock()
    _auto_queue_tasks: list[asyncio.Task] = []

    async def _run_auto_queue_bg(r: dict) -> None:
        async with _auto_queue_lock:
            await asyncio.to_thread(maybe_auto_queue, r)

    async def _run_auto_queue_questions_bg(r: dict) -> None:
        async with _auto_queue_lock:
            await asyncio.to_thread(maybe_auto_queue_questions, r)

    async def pop_next_candidate_async() -> tuple[dict | None, int]:
        """Thread-safe async pop: refills queue off the event loop under _queue_lock."""
        global dispatched_count
        async with _queue_lock:
            while dispatched_count < MAX_PAPERS:
                if not pending_queue:
                    await asyncio.to_thread(refill_queue)
                while not pending_queue:
                    in_flight_aq = [t for t in _auto_queue_tasks if not t.done()]
                    if not in_flight_aq:
                        break
                    await asyncio.wait(in_flight_aq, return_when=asyncio.FIRST_COMPLETED)
                    await asyncio.to_thread(refill_queue)
                if not pending_queue:
                    return None, dispatched_count
                item = pending_queue.pop(0)
                pmid = _normalize_pmid(item.get("pmid"))
                if item["issue_number"] in attempted_issues or (pmid and pmid in seen_pmids):
                    continue
                attempted_issues.add(item["issue_number"])
                if pmid:
                    seen_pmids.add(pmid)
                dispatched_count += 1
                return item, dispatched_count
            return None, dispatched_count

    async def worker_slot(slot_idx: int) -> int:
        processed = 0
        while True:
            item, idx = await pop_next_candidate_async()
            if item is None:
                log(f"[slot {slot_idx + 1}] Queue exhausted or max_papers reached; exiting after {processed} paper(s).")
                return processed
            log(f"[slot {slot_idx + 1}] Dispatching ({idx}/{MAX_PAPERS}): #{item['issue_number']} (PMID:{item['pmid']})")
            r = await process_one_paper(item)
            all_results.append(r)
            processed += 1
            log(
                f"[slot {slot_idx + 1}] Finished ({len(all_results)}/{MAX_PAPERS}) "
                f"Issue #{r['issue_number']} (PMID:{r['pmid']}): {r['final_status']}"
            )
            if r.get("final_status") == "dirk_blocked":
                await asyncio.to_thread(maybe_label_needs_pdf_issue, r)
            if AUTO_QUEUE_CITED and r.get("cited_primary_pmids"):
                _auto_queue_tasks.append(asyncio.create_task(_run_auto_queue_bg(r)))
            if AUTO_QUEUE_QUESTIONS and (
                r.get("open_questions")
                or (r.get("stages", {}).get("dirk") or {}).get("status") == "ok"
            ):
                _auto_queue_tasks.append(asyncio.create_task(_run_auto_queue_questions_bg(r)))

    await parallel(list(range(worker_count)), worker_slot)

    if _auto_queue_tasks:
        pending_aq = [t for t in _auto_queue_tasks if not t.done()]
        if pending_aq:
            log(f"Waiting for {len(pending_aq)} background auto-queue task(s) to finish...")
        await asyncio.gather(*_auto_queue_tasks, return_exceptions=True)

phase("Summary")
if _ISSUES_CACHE_PATH is not None:
    _ISSUES_CACHE_PATH.unlink(missing_ok=True)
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
        "queue_oa_only": QUEUE_OA_ONLY,
        "primary_only": PRIMARY_ONLY,
        "auto_queue_cited": AUTO_QUEUE_CITED,
        "auto_queue_questions": AUTO_QUEUE_QUESTIONS,
        "max_new_issues_per_paper": MAX_NEW_PER_PAPER,
        "include_archie": INCLUDE_ARCHIE,
        "model_config": str(MODEL_CONFIG_PATH.relative_to(REPO)) if MODEL_CONFIG_PATH.is_relative_to(REPO) else str(MODEL_CONFIG_PATH),
        "coordinator_model": COORDINATOR_MODEL,
        "stage_models": STAGE_MODELS,
        "issues": EXPLICIT_ISSUES,
        "dry_run": DRY_RUN,
    },
    "papers_attempted": len(all_results),
    "completed_through_rey": sum(1 for r in all_results if r["final_status"] == "completed_through_rey"),
    "accepted_ids": accepted_ids,
    "rejected_ids": rejected_ids,
    "new_issues_queued": len(total_queued_issues),
    "queued_issues": total_queued_issues,
    "new_questions_queued": len(total_queued_questions),
    "queued_questions": total_queued_questions,
    "held_or_blocked": [
        {
            "issue_number": r["issue_number"],
            "pmid": r["pmid"],
            "final_status": r["final_status"],
            **({"held_claim_ids": r["held_claim_ids"]} if r.get("held_claim_ids") else {}),
        }
        for r in all_results
        if r["final_status"] not in ("completed_through_rey", "completed_catalogue_or_secondary_only", "dry_run")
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
        log(f"Logged run {RUN_ID} to logs/claim_pipeline_runs_log.jsonl (commit {log_res.get('pushed_sha')})")
    finally:
        Path(rec_path).unlink(missing_ok=True)

print(json.dumps(summary, indent=2))
_ROUTINE_TRIAGE_STATUSES = {
    "dirk_skipped",
    "dirk_blocked",
    "partial_rey_with_archie_held",
    "archie_contradicted_held_for_pi",
    "archie_blocked_held_for_pi",
}
_unexpected_failures = [
    item for item in summary["held_or_blocked"]
    if item["final_status"] not in _ROUTINE_TRIAGE_STATUSES
]
if summary["held_or_blocked"] and not DRY_RUN:
    log(
        f"Post-run triage: {len(summary['held_or_blocked'])} paper(s) in held_or_blocked "
        f"({len(_unexpected_failures)} unexpected failure(s))."
    )
if _unexpected_failures and not DRY_RUN:
    raise RuntimeError(
        f"Incomplete review ({len(_unexpected_failures)} unexpected failure(s)): "
        "inspect held_or_blocked before retrying individual IDs"
    )
