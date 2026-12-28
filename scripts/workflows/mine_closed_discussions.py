"""Antigravity `run_workflow` script: batched Discussion-section open-question mining for OA papers.

Mines explicit open scientific questions from Discussion/Conclusion sections of open-access
NF1 papers that are not yet recorded in `questions/mined_papers.csv`, using **zero GitHub API
calls**. Every returned `discussion_quote` is deterministically verified as a verbatim
(whitespace-normalized) substring of that paper's sliced Discussion text before recording into
`questions/backlog.jsonl` + `questions/mined_papers.csv`.

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/mine_closed_discussions.py",
        Description="Mine open questions from unmined OA paper Discussions (0 GitHub API calls)",
        Args={
            "max_papers": 50,     # maximum unmined OA papers to process
            "batch_size": 5,      # sliced Discussions per read-only LLM agent call
            "concurrency": 10,    # parallel fetches / LLM batches
            "model": "flash",     # model tier: flash | flash_lite | inherit | pro
            "dry_run": False,     # True -> skip git commits/pushes
        },
    )
"""
import asyncio
import json
import re
import subprocess
import tempfile
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")
QUESTION_QUEUE_CLI = REPO / "scripts" / "question_queue.py"

MAX_PAPERS = max(1, int(args.get("max_papers", 50)))
BATCH_SIZE = max(1, int(args.get("batch_size", 5)))
CONCURRENCY = max(1, int(args.get("concurrency", 10)))
MODEL = str(args.get("model", "flash") or "flash")
DRY_RUN = bool(args.get("dry_run", False))

DISCUSSION_MAX_CHARS = 14000

_DISCUSSION_HEADING_RE = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:(?:\d+|[IVX]+)[.)]?[ \t]+)?"
    r"discussion(?:\s+and\s+conclusions?|\s+&\s+conclusions?)?[ \t]*:?[ \t]*$"
)
_TRAILING_SECTION_RE = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:(?:\d+|[IVX]+)[.)]?[ \t]+)?"
    r"(?:references|bibliography|acknowledg(?:e)?ments?|supplementary\s+material(?:s)?)[ \t]*:?[ \t]*$"
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def slice_discussion_section(full_text: str, max_chars: int = DISCUSSION_MAX_CHARS) -> str | None:
    """Slice ONLY the Discussion+Conclusion section from the last standalone Discussion heading."""
    if not full_text:
        return None
    matches = list(_DISCUSSION_HEADING_RE.finditer(full_text))
    if not matches:
        return None
    last_match = matches[-1]
    tail = full_text[last_match.start():]
    after_heading = full_text[last_match.end():]
    trailing = _TRAILING_SECTION_RE.search(after_heading)
    if trailing is not None:
        cutoff = (last_match.end() - last_match.start()) + trailing.start()
        tail = tail[:cutoff]
    body_only = tail[last_match.end() - last_match.start():].strip()
    if len(body_only) < 50:
        return None
    return tail.strip()[:max_chars]


def is_verbatim_quote(quote: str | None, discussion_text: str) -> bool:
    """Deterministically verify that `quote` is an exact whitespace-normalized substring."""
    norm_q = _norm_ws(quote or "")
    if len(norm_q) < 15:
        return False
    return norm_q in _norm_ws(discussion_text)


def run_question_queue_cli(*cli_args: str) -> dict | list:
    cmd = ["uv", "run", "--project", str(REPO), "python", str(QUESTION_QUEUE_CLI), "--repo-root", str(REPO), *cli_args]
    res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def fetch_paper_discussion(item: dict) -> dict:
    """Fetch full text via `PaperFetcher` and slice the Discussion+Conclusion section."""
    pmid = str(item["pmid"]).strip()
    source_issue = item.get("source_issue")
    code = (
        "import json, sys; from literature.fetcher import PaperFetcher; "
        "p = PaperFetcher().fetch(sys.argv[1]); "
        "print(json.dumps({"
        "'pmid': p.pmid or sys.argv[1], "
        "'year': p.year, "
        "'title': p.title or '', "
        "'has_full_text': bool(p.full_text), "
        "'full_text': p.full_text or ''"
        "}, ensure_ascii=False))"
    )
    try:
        res = subprocess.run(
            ["uv", "run", "--project", str(REPO), "python", "-c", code, pmid],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {
                "pmid": pmid,
                "source_issue": source_issue,
                "year": None,
                "title": "",
                "status": "no_full_text",
                "discussion_text": None,
            }
        data = json.loads(res.stdout.strip().splitlines()[-1])
    except Exception:
        return {
            "pmid": pmid,
            "source_issue": source_issue,
            "year": None,
            "title": "",
            "status": "no_full_text",
            "discussion_text": None,
        }

    full_text = data.get("full_text") or ""
    if not data.get("has_full_text") or len(full_text.strip()) < 200:
        return {
            "pmid": pmid,
            "source_issue": source_issue,
            "year": data.get("year"),
            "title": data.get("title") or "",
            "status": "no_full_text",
            "discussion_text": None,
        }

    discussion = slice_discussion_section(full_text, max_chars=DISCUSSION_MAX_CHARS)
    if not discussion:
        return {
            "pmid": pmid,
            "source_issue": source_issue,
            "year": data.get("year"),
            "title": data.get("title") or "",
            "status": "no_discussion",
            "discussion_text": None,
        }

    return {
        "pmid": pmid,
        "source_issue": source_issue,
        "year": data.get("year"),
        "title": data.get("title") or "",
        "status": "ok",
        "discussion_text": discussion,
    }


def record_paper_outcome(
    pmid: str,
    questions: list[dict],
    *,
    source_issue: int | None = None,
    source_year: int | None = None,
    status: str | None = None,
) -> dict:
    """Record verified questions and/or ledger status via `question_queue.py record-mined --push`."""
    cli_args = ["record-mined", "--source-pmid", pmid]
    if source_year is not None:
        cli_args.extend(["--source-year", str(source_year)])
    if source_issue is not None:
        cli_args.extend(["--source-issue", str(source_issue)])
    if status is not None:
        cli_args.extend(["--status", status])
    if DRY_RUN:
        cli_args.append("--dry-run")
    else:
        cli_args.append("--push")

    tmp_path: str | None = None
    try:
        if questions:
            with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
                json.dump(questions, tf, ensure_ascii=False)
                tmp_path = tf.name
            cli_args.extend(["--input", tmp_path])
        return run_question_queue_cli(*cli_args)
    finally:
        if tmp_path:
            Path(tmp_path).unlink(missing_ok=True)


BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "papers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pmid": {"type": "string"},
                    "questions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "question": {"type": "string"},
                                "discussion_quote": {"type": "string"},
                                "source_year": {"type": ["integer", "null"]},
                            },
                            "required": ["question", "discussion_quote", "source_year"],
                        },
                    },
                },
                "required": ["pmid", "questions"],
            },
        }
    },
    "required": ["papers"],
}


def build_batch_prompt(batch: list[dict]) -> str:
    sections: list[str] = []
    for p in batch:
        sections.append(
            f"=== PAPER PMID:{p['pmid']} (year={p.get('year')}) ===\n"
            f"Title: {p.get('title', '')}\n\n"
            f"{p['discussion_text']}\n"
        )
    joined = "\n".join(sections)
    return (
        "You are a read-only scientific question miner for the NF1 knowledge graph.\n"
        "Do NOT call any tools, edit any files, or run any commands. Read ONLY the sliced "
        "Discussion/Conclusion sections below and return the exact JSON via `finish`.\n\n"
        "For each paper, extract 0 to 5 explicit, falsifiable open scientific questions relevant to "
        "Neurofibromatosis Type 1 (NF1) biology, genetics, therapeutics, or clinical outcomes that the "
        "authors explicitly flag as unknown, unresolved, conflicting, or needing future study.\n"
        "Rules:\n"
        "- Every `question` must be a clear, standalone, atomic scientific question ending with `?`.\n"
        "- Every `discussion_quote` MUST be copied 100% VERBATIM from that paper's text below "
        "(exact substring, no paraphrasing, no ellipses, no edits; non-verbatim quotes are automatically dropped).\n"
        "- Return `questions: []` for any paper whose Discussion raises no explicit NF1 open scientific questions.\n"
        "- Return one entry in `papers` for every PMID listed below.\n\n"
        f"{joined}"
    )


# ── Phase 1: Discover unmined OA papers ────────────────────────────────────────
phase("Discover unmined OA papers")
unmined = run_question_queue_cli("list-unmined-oa", "--limit", str(MAX_PAPERS))
log(
    f"Found {len(unmined)} unmined OA paper(s) "
    f"(max_papers={MAX_PAPERS}, batch_size={BATCH_SIZE}, concurrency={CONCURRENCY}, model={MODEL}, dry_run={DRY_RUN})"
)

if not unmined:
    log("Nothing to mine. Done.")
else:
    # ── Phase 2: Fetch & slice Discussions ─────────────────────────────────────
    phase("Fetch & slice Discussions")
    fetch_sem = asyncio.Semaphore(CONCURRENCY)

    async def _fetch_one(item: dict) -> dict:
        async with fetch_sem:
            return await asyncio.to_thread(fetch_paper_discussion, item)

    fetched = await asyncio.gather(*[_fetch_one(item) for item in unmined])

    ready_papers: list[dict] = []
    skipped_counts = {"no_full_text": 0, "no_discussion": 0}
    for p in fetched:
        if p["status"] == "ok":
            ready_papers.append(p)
        else:
            skipped_counts[p["status"]] = skipped_counts.get(p["status"], 0) + 1
            try:
                record_paper_outcome(
                    p["pmid"],
                    [],
                    source_issue=p.get("source_issue"),
                    source_year=p.get("year"),
                    status=p["status"],
                )
            except Exception as exc:
                log(f"WARNING: Failed to record {p['status']} for PMID:{p['pmid']}: {exc}")

    log(
        f"Sliced {len(ready_papers)} Discussion section(s); "
        f"skipped {skipped_counts['no_full_text']} no_full_text, "
        f"{skipped_counts['no_discussion']} no_discussion (0 LLM tokens spent on skipped papers)"
    )

    # ── Phase 3: Batched read-only LLM mining ──────────────────────────────────
    phase("Mine open questions (batched)")
    batches = [ready_papers[i:i + BATCH_SIZE] for i in range(0, len(ready_papers), BATCH_SIZE)]
    agent_sem = asyncio.Semaphore(CONCURRENCY)

    async def _mine_batch(batch_info: tuple[int, list[dict]]) -> dict:
        idx, batch = batch_info
        pmids_label = ",".join(p["pmid"] for p in batch)
        async with agent_sem:
            return await agent(
                build_batch_prompt(batch),
                schema=BATCH_SCHEMA,
                role=f"Mine batch {idx + 1}/{len(batches)} ({pmids_label})",
                workspace="inherit",
                model=MODEL,
            )

    batch_outputs = await parallel(list(enumerate(batches)), _mine_batch) if batches else []

    # Index LLM results by normalized numeric PMID
    mined_by_pmid: dict[str, list[dict]] = {}
    for out in batch_outputs:
        for entry in out.get("papers") or []:
            p_raw = str(entry.get("pmid") or "").strip()
            p_key = p_raw[5:].strip() if p_raw.upper().startswith("PMID:") else p_raw
            if p_key:
                mined_by_pmid[p_key] = entry.get("questions") or []

    # ── Phase 4: Verbatim verification & git-native recording ──────────────────
    phase("Verify verbatim quotes & record")
    total_recorded = 0
    total_dropped_non_verbatim = 0
    papers_with_questions = 0
    papers_no_questions = 0

    for p in ready_papers:
        pmid = p["pmid"]
        raw_qs = mined_by_pmid.get(pmid, [])
        verified_qs: list[dict] = []
        for q in raw_qs:
            quote = q.get("discussion_quote")
            if not is_verbatim_quote(quote, p["discussion_text"]):
                total_dropped_non_verbatim += 1
                continue
            verified_qs.append(
                {
                    "question": q["question"],
                    "discussion_quote": quote,
                    "source_year": q.get("source_year") if q.get("source_year") is not None else p.get("year"),
                }
            )

        status = "mined" if verified_qs else "no_questions"
        try:
            rec_res = record_paper_outcome(
                pmid,
                verified_qs,
                source_issue=p.get("source_issue"),
                source_year=p.get("year"),
                status=status,
            )
            n_rec = len(rec_res.get("recorded") or [])
            total_recorded += n_rec
            if verified_qs:
                papers_with_questions += 1
            else:
                papers_no_questions += 1
        except Exception as exc:
            log(f"WARNING: Failed to record mined results for PMID:{pmid}: {exc}")

    # ── Phase 5: Summary ───────────────────────────────────────────────────────
    phase("Summary")
    summary = {
        "unmined_checked": len(unmined),
        "discussions_sliced": len(ready_papers),
        "skipped_no_full_text": skipped_counts["no_full_text"],
        "skipped_no_discussion": skipped_counts["no_discussion"],
        "batches_run": len(batches),
        "papers_with_questions": papers_with_questions,
        "papers_no_questions": papers_no_questions,
        "questions_recorded": total_recorded,
        "quotes_dropped_non_verbatim": total_dropped_non_verbatim,
        "dry_run": DRY_RUN,
    }
    log(json.dumps(summary, indent=2))
