"""Antigravity `run_workflow` script: scalable Discussion-section open-question mining for OA papers.

Mines explicit open scientific questions from Discussion/Conclusion sections of open-access
NF1 papers not yet recorded in `questions/mined_papers.csv`, using **zero GitHub API calls**:
  - Polite API throttling (`fetch_concurrency`, `fetch_delay`) + exponential-backoff retries
    on HTTP 429 / 5xx / transient network errors (transient failures are NEVER recorded as
    `no_full_text`, so they retry cleanly on subsequent runs).
  - Europe PMC `fullTextXML` JATS fallback whenever `PaperFetcher` returns empty full text
    or fails and a `pmcid` is available.
  - Chunked streaming execution (`chunk_size`, default 100 papers): fetch+slice chunk ->
    parallel read-only Dirk LLM batches -> 1 atomic git commit & push via `record-mined-batch --push`.
  - Every returned `discussion_quote` is deterministically verified (`is_verbatim_quote`) as a
    verbatim (whitespace-normalized) substring of that paper's sliced Discussion text.

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/mine_closed_discussions.py",
        Description="Mine open questions from unmined OA paper Discussions (0 GitHub API calls)",
        Args={
            "max_papers": 5000,       # maximum unmined OA papers to process
            "chunk_size": 100,        # papers per checkpointed fetch->mine->push chunk
            "batch_size": 5,          # sliced Discussions per read-only Dirk agent call
            "concurrency": 10,        # parallel LLM agent batches
            "fetch_concurrency": 3,   # polite parallel fetch slots (NCBI/EPMC friendly)
            "fetch_delay": 0.4,       # seconds to pause per fetch slot
            "model": "flash",         # model tier: flash | flash_lite | inherit | pro
            "dry_run": False,         # True -> skip git commits/pushes
        },
    )
"""
import asyncio
import importlib.util
import json
import random
import sys
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")

_DM_PATH = REPO / "scripts" / "discussion_miner.py"
_DM_SPEC = importlib.util.spec_from_file_location("nf1_discussion_miner", _DM_PATH)
_DM_MOD = importlib.util.module_from_spec(_DM_SPEC)
sys.modules[_DM_SPEC.name] = _DM_MOD
_DM_SPEC.loader.exec_module(_DM_MOD)

MAX_PAPERS = max(1, int(args.get("max_papers", 50)))
CHUNK_SIZE = max(1, int(args.get("chunk_size", 100)))
BATCH_SIZE = max(1, int(args.get("batch_size", 5)))
CONCURRENCY = max(1, int(args.get("concurrency", 10)))
FETCH_CONCURRENCY = max(1, int(args.get("fetch_concurrency", 3)))
FETCH_DELAY = max(0.0, float(args.get("fetch_delay", 0.4)))
RANDOM_SAMPLE = bool(args.get("random_sample", False))
RANDOM_SEED = int(args.get("random_seed", 42))
MODEL = str(args.get("model", "flash") or "flash")
DRY_RUN = bool(args.get("dry_run", False))

# ── Phase 1: Discover unmined OA papers ────────────────────────────────────────
phase("Discover unmined OA papers")
if RANDOM_SAMPLE:
    all_unmined = _DM_MOD.run_question_queue_cli(REPO, "list-unmined-oa", "--limit", "10000")
    rng = random.Random(RANDOM_SEED)
    rng.shuffle(all_unmined)
    unmined = all_unmined[:MAX_PAPERS]
else:
    unmined = _DM_MOD.run_question_queue_cli(REPO, "list-unmined-oa", "--limit", str(MAX_PAPERS))
log(
    f"Found {len(unmined)} unmined OA paper(s) "
    f"(max_papers={MAX_PAPERS}, chunk_size={CHUNK_SIZE}, batch_size={BATCH_SIZE}, "
    f"concurrency={CONCURRENCY}, fetch_concurrency={FETCH_CONCURRENCY}, "
    f"fetch_delay={FETCH_DELAY}, model={MODEL}, dry_run={DRY_RUN})"
)

if not unmined:
    log("Nothing to mine. Done.")
else:
    chunks = [unmined[i:i + CHUNK_SIZE] for i in range(0, len(unmined), CHUNK_SIZE)]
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
        phase(f"Chunk {chunk_idx}/{len(chunks)} ({len(chunk)} papers): fetch, mine, push")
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
            f"[Chunk {chunk_idx}/{len(chunks)}] Sliced {len(ready_papers)} Discussion(s); "
            f"no_full_text={chunk_no_full_text}, no_discussion={chunk_no_discussion}, "
            f"transient_error={chunk_transient} (not recorded)"
        )

        batches = [ready_papers[i:i + BATCH_SIZE] for i in range(0, len(ready_papers), BATCH_SIZE)]

        async def _mine_batch(batch_info: tuple[int, list[dict]]) -> dict:
            idx, batch = batch_info
            pmids_label = ",".join(p["pmid"] for p in batch)
            async with agent_sem:
                return await agent(
                    _DM_MOD.build_dirk_discussion_batch_prompt(batch),
                    schema=_DM_MOD.BATCH_SCHEMA,
                    role=f"Dirk Discussion Miner c{chunk_idx}/{len(chunks)} batch {idx + 1}/{len(batches)} ({pmids_label})",
                    workspace="inherit",
                    model=MODEL,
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
                    f"[Chunk {chunk_idx}/{len(chunks)}] Committed batch: "
                    f"papers={len(chunk_outcomes)}, recorded={n_rec}, "
                    f"pushed={rec_res.get('pushed', False)}, sha={rec_res.get('pushed_sha')}"
                )
            except Exception as exc:
                log(f"WARNING: [Chunk {chunk_idx}/{len(chunks)}] Failed to record batch: {exc}")

    # ── Final Summary ──────────────────────────────────────────────────────────
    phase("Summary")
    summary = {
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
        "dry_run": DRY_RUN,
    }
    log(json.dumps(summary, indent=2))
