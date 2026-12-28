"""Antigravity `run_workflow` script: scalable Discussion-section open-question mining for OA papers.

Mines explicit open scientific questions from Discussion/Conclusion sections of open-access
NF1 papers not yet recorded in `questions/mined_papers.csv`, using **zero GitHub API calls**:
  - Polite API throttling (`fetch_concurrency`, `fetch_delay`) + exponential-backoff retries
    on HTTP 429 / 5xx / transient network errors (transient failures are NEVER recorded as
    `no_full_text`, so they retry cleanly on subsequent runs).
  - Europe PMC `fullTextXML` JATS fallback whenever `PaperFetcher` returns empty full text
    or fails and a `pmcid` is available.
  - Chunked streaming execution (`chunk_size`, default 100 papers): fetch+slice chunk ->
    parallel read-only LLM batches -> 1 atomic git commit & push via `record-mined-batch --push`.
  - Every returned `discussion_quote` is deterministically verified as a verbatim
    (whitespace-normalized) substring of that paper's sliced Discussion text.

Invoke from Antigravity via `run_workflow`:
    run_workflow(
        ScriptPath="/home/gway/repos/nf1-swarm/scripts/workflows/mine_closed_discussions.py",
        Description="Mine open questions from unmined OA paper Discussions (0 GitHub API calls)",
        Args={
            "max_papers": 5000,       # maximum unmined OA papers to process
            "chunk_size": 100,        # papers per checkpointed fetch->mine->push chunk
            "batch_size": 5,          # sliced Discussions per read-only LLM agent call
            "concurrency": 10,        # parallel LLM agent batches
            "fetch_concurrency": 3,   # polite parallel fetch slots (NCBI/EPMC friendly)
            "fetch_delay": 0.4,       # seconds to pause per fetch slot
            "model": "flash",         # model tier: flash | flash_lite | inherit | pro
            "dry_run": False,         # True -> skip git commits/pushes
        },
    )
"""
import asyncio
import json
import random
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(WORKSPACES[0]) if WORKSPACES else Path("/home/gway/repos/nf1-swarm")
QUESTION_QUEUE_CLI = REPO / "scripts" / "question_queue.py"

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

DISCUSSION_MAX_CHARS = 14000
FETCH_MAX_RETRIES = 3
EUROPE_PMC_FULLTEXT_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
USER_AGENT = "nf1-swarm/0.1 (mailto:nf1-swarm@example.org)"
TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})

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


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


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


def _extract_element_blocks(elem: ET.Element) -> str:
    """Extract clean readable text from a JATS XML element, preserving paragraph/title breaks."""
    blocks: list[str] = []
    for node in elem.iter():
        tag = _local_tag(node.tag)
        if tag in ("title", "p"):
            txt = _norm_ws("".join(node.itertext()))
            if txt:
                blocks.append(txt)
    if blocks:
        return "\n\n".join(blocks)
    return _norm_ws("".join(elem.itertext()))


def parse_europe_pmc_jats_discussion(
    xml_text: str,
    max_chars: int = DISCUSSION_MAX_CHARS,
) -> tuple[str | None, bool, dict]:
    """Parse Europe PMC JATS `fullTextXML` to extract Discussion/Conclusion sections.

    Returns `(discussion_text, has_full_text, meta)` where `meta` has optional `title` and `year`.
    """
    meta: dict = {"title": "", "year": None}
    if not xml_text or not xml_text.strip():
        return None, False, meta
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None, False, meta

    for elem in root.iter():
        tag = _local_tag(elem.tag)
        if tag == "article-title" and not meta["title"]:
            meta["title"] = _norm_ws("".join(elem.itertext()))
        elif tag == "pub-date" and meta["year"] is None:
            for child in elem:
                if _local_tag(child.tag) == "year":
                    y_txt = (child.text or "").strip()
                    if y_txt.isdigit() and 1900 <= int(y_txt) <= 2100:
                        meta["year"] = int(y_txt)
                        break

    body = None
    for elem in root.iter():
        if _local_tag(elem.tag) == "body":
            body = elem
            break
    search_root = body if body is not None else root

    matched_sections: list[str] = []

    def _walk_sec(parent: ET.Element) -> None:
        for child in parent:
            if _local_tag(child.tag) == "sec":
                sec_type = (child.attrib.get("sec-type") or "").strip().lower()
                title_text = ""
                for sub in child:
                    if _local_tag(sub.tag) == "title":
                        title_text = _norm_ws("".join(sub.itertext())).lower()
                        break
                if (
                    "discussion" in sec_type
                    or "conclusion" in sec_type
                    or "discussion" in title_text
                    or "conclusion" in title_text
                ):
                    sec_txt = _extract_element_blocks(child)
                    if len(sec_txt) >= 50:
                        matched_sections.append(sec_txt)
                    continue
            _walk_sec(child)

    _walk_sec(search_root)

    if matched_sections:
        joined = "\n\n".join(matched_sections).strip()
        if len(joined) >= 50:
            return joined[:max_chars], True, meta

    full_body = _extract_element_blocks(search_root)
    if len(full_body.strip()) < 200:
        return None, False, meta
    sliced = slice_discussion_section(full_body, max_chars=max_chars)
    return sliced, True, meta


def fetch_europe_pmc_discussion(
    pmcid: str,
    max_retries: int = FETCH_MAX_RETRIES,
) -> dict:
    """Fetch Europe PMC `fullTextXML` for `pmcid` with exponential backoff on transient errors."""
    norm_pmcid = pmcid.strip().upper()
    if not norm_pmcid:
        return {"status": "no_full_text", "discussion_text": None, "year": None, "title": ""}
    if not norm_pmcid.startswith("PMC"):
        norm_pmcid = f"PMC{norm_pmcid}"
    url = EUROPE_PMC_FULLTEXT_URL.format(pmcid=norm_pmcid)

    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as resp:
                xml_text = resp.read().decode("utf-8", errors="replace")
            discussion, has_full_text, meta = parse_europe_pmc_jats_discussion(
                xml_text, max_chars=DISCUSSION_MAX_CHARS
            )
            if discussion:
                return {
                    "status": "ok",
                    "discussion_text": discussion,
                    "year": meta.get("year"),
                    "title": meta.get("title") or "",
                }
            if has_full_text:
                return {
                    "status": "no_discussion",
                    "discussion_text": None,
                    "year": meta.get("year"),
                    "title": meta.get("title") or "",
                }
            return {
                "status": "no_full_text",
                "discussion_text": None,
                "year": meta.get("year"),
                "title": meta.get("title") or "",
            }
        except urllib.error.HTTPError as exc:
            if exc.code in TRANSIENT_HTTP_CODES:
                if attempt + 1 < max_retries:
                    time.sleep(2 ** attempt)
                    continue
                return {"status": "transient_error", "discussion_text": None, "year": None, "title": ""}
            return {"status": "no_full_text", "discussion_text": None, "year": None, "title": ""}
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt + 1 < max_retries:
                time.sleep(2 ** attempt)
                continue
            return {"status": "transient_error", "discussion_text": None, "year": None, "title": ""}
        except Exception:
            return {"status": "no_full_text", "discussion_text": None, "year": None, "title": ""}

    return {"status": "transient_error", "discussion_text": None, "year": None, "title": ""}


def run_question_queue_cli(*cli_args: str) -> dict | list:
    cmd = ["uv", "run", "--project", str(REPO), "python", str(QUESTION_QUEUE_CLI), "--repo-root", str(REPO), *cli_args]
    res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def _fetch_via_paper_fetcher(pmid: str, max_retries: int = FETCH_MAX_RETRIES) -> dict:
    """Call `PaperFetcher().fetch(pmid)` with exponential backoff on HTTP 429 / transient errors."""
    code = (
        "import json, sys, requests; from literature.fetcher import PaperFetcher\n"
        "pmid = sys.argv[1]\n"
        "try:\n"
        "    p = PaperFetcher().fetch(pmid)\n"
        "    print(json.dumps({\n"
        "        'ok': True,\n"
        "        'pmid': p.pmid or pmid,\n"
        "        'pmcid': p.pmcid or '',\n"
        "        'year': p.year,\n"
        "        'title': p.title or '',\n"
        "        'has_full_text': bool(p.full_text),\n"
        "        'full_text': p.full_text or '',\n"
        "    }, ensure_ascii=False))\n"
        "except requests.HTTPError as exc:\n"
        "    status = exc.response.status_code if exc.response is not None else None\n"
        "    transient = status in (429, 500, 502, 503, 504)\n"
        "    print(json.dumps({'ok': False, 'transient': transient, 'error': f'HTTP {status}: {exc}'}))\n"
        "except (requests.Timeout, requests.ConnectionError, TimeoutError, OSError) as exc:\n"
        "    print(json.dumps({'ok': False, 'transient': True, 'error': str(exc)}))\n"
        "except Exception as exc:\n"
        "    msg = str(exc)\n"
        "    transient = any(tok in msg.lower() for tok in ('429', 'too many requests', 'timed out', 'timeout', 'connection', '503', '502', '504'))\n"
        "    print(json.dumps({'ok': False, 'transient': transient, 'error': msg}))\n"
    )
    last_transient = False
    for attempt in range(max_retries):
        try:
            res = subprocess.run(
                ["uv", "run", "--project", str(REPO), "python", "-c", code, pmid],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
        except subprocess.TimeoutExpired:
            last_transient = True
            if attempt + 1 < max_retries:
                time.sleep(2 ** attempt)
                continue
            return {"ok": False, "transient": True, "error": "subprocess timeout"}
        except Exception as exc:
            return {"ok": False, "transient": True, "error": str(exc)}

        stdout_lines = [ln for ln in (res.stdout or "").splitlines() if ln.strip()]
        if res.returncode == 0 and stdout_lines:
            try:
                data = json.loads(stdout_lines[-1])
            except json.JSONDecodeError:
                data = {"ok": False, "transient": False, "error": "invalid json from PaperFetcher"}
            if data.get("ok"):
                return data
            last_transient = bool(data.get("transient"))
            if last_transient and attempt + 1 < max_retries:
                time.sleep(2 ** attempt)
                continue
            return data

        stderr_lower = (res.stderr or "").lower()
        last_transient = any(
            tok in stderr_lower
            for tok in ("429", "too many requests", "timed out", "timeout", "connection", "503", "502", "504")
        )
        if last_transient and attempt + 1 < max_retries:
            time.sleep(2 ** attempt)
            continue
        return {"ok": False, "transient": last_transient, "error": (res.stderr or "").strip()[:300]}

    return {"ok": False, "transient": last_transient, "error": "max retries exhausted"}


def fetch_paper_discussion(item: dict) -> dict:
    """Fetch full text via `PaperFetcher` (with retry + Europe PMC `fullTextXML` fallback) and slice Discussion."""
    pmid = str(item["pmid"]).strip()
    source_issue = item.get("source_issue")
    pmcid = str(item.get("pmcid") or "").strip().upper() or None

    pf = _fetch_via_paper_fetcher(pmid, max_retries=FETCH_MAX_RETRIES)
    pf_transient = bool(not pf.get("ok") and pf.get("transient"))
    resolved_pmcid = pmcid or (str(pf.get("pmcid") or "").strip().upper() or None)
    year = pf.get("year")
    title = pf.get("title") or ""

    if pf.get("ok"):
        full_text = pf.get("full_text") or ""
        if pf.get("has_full_text") and len(full_text.strip()) >= 200:
            discussion = slice_discussion_section(full_text, max_chars=DISCUSSION_MAX_CHARS)
            if discussion:
                return {
                    "pmid": pmid,
                    "source_issue": source_issue,
                    "year": year,
                    "title": title,
                    "status": "ok",
                    "discussion_text": discussion,
                }
            # Full text existed but plain-text heading regex didn't match; try JATS <sec> if pmcid is known
            if resolved_pmcid:
                epmc = fetch_europe_pmc_discussion(resolved_pmcid, max_retries=FETCH_MAX_RETRIES)
                if epmc["status"] == "ok":
                    return {
                        "pmid": pmid,
                        "source_issue": source_issue,
                        "year": year if year is not None else epmc.get("year"),
                        "title": title or epmc.get("title") or "",
                        "status": "ok",
                        "discussion_text": epmc["discussion_text"],
                    }
            return {
                "pmid": pmid,
                "source_issue": source_issue,
                "year": year,
                "title": title,
                "status": "no_discussion",
                "discussion_text": None,
            }

    # PaperFetcher failed or returned empty full_text -> Europe PMC fullTextXML fallback when pmcid is available
    if resolved_pmcid:
        epmc = fetch_europe_pmc_discussion(resolved_pmcid, max_retries=FETCH_MAX_RETRIES)
        if epmc["status"] == "ok":
            return {
                "pmid": pmid,
                "source_issue": source_issue,
                "year": year if year is not None else epmc.get("year"),
                "title": title or epmc.get("title") or "",
                "status": "ok",
                "discussion_text": epmc["discussion_text"],
            }
        if epmc["status"] == "no_discussion":
            return {
                "pmid": pmid,
                "source_issue": source_issue,
                "year": year if year is not None else epmc.get("year"),
                "title": title or epmc.get("title") or "",
                "status": "no_discussion",
                "discussion_text": None,
            }
        if epmc["status"] == "transient_error" or pf_transient:
            return {
                "pmid": pmid,
                "source_issue": source_issue,
                "year": year,
                "title": title,
                "status": "transient_error",
                "discussion_text": None,
            }
        return {
            "pmid": pmid,
            "source_issue": source_issue,
            "year": year,
            "title": title,
            "status": "no_full_text",
            "discussion_text": None,
        }

    return {
        "pmid": pmid,
        "source_issue": source_issue,
        "year": year,
        "title": title,
        "status": "transient_error" if pf_transient else "no_full_text",
        "discussion_text": None,
    }


def record_chunk_outcomes(outcomes: list[dict]) -> dict:
    """Atomically record & push an entire chunk of paper outcomes in ONE commit via `record-mined-batch`."""
    if not outcomes:
        return {"papers_processed": 0, "recorded": [], "pushed": False, "pushed_sha": None}

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
            json.dump(outcomes, tf, ensure_ascii=False)
            tmp_path = tf.name
        cli_args = ["record-mined-batch", "--input", tmp_path]
        if DRY_RUN:
            cli_args.append("--dry-run")
        else:
            cli_args.append("--push")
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
if RANDOM_SAMPLE:
    all_unmined = run_question_queue_cli("list-unmined-oa", "--limit", "10000")
    rng = random.Random(RANDOM_SEED)
    rng.shuffle(all_unmined)
    unmined = all_unmined[:MAX_PAPERS]
else:
    unmined = run_question_queue_cli("list-unmined-oa", "--limit", str(MAX_PAPERS))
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
                return await asyncio.to_thread(fetch_paper_discussion, item)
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
                    build_batch_prompt(batch),
                    schema=BATCH_SCHEMA,
                    role=f"Chunk {chunk_idx}/{len(chunks)} batch {idx + 1}/{len(batches)} ({pmids_label})",
                    workspace="inherit",
                    model=MODEL,
                )

        batch_outputs = await parallel(list(enumerate(batches)), _mine_batch) if batches else []
        total_batches_run += len(batches)

        mined_by_pmid: dict[str, list[dict]] = {}
        for out in batch_outputs:
            for entry in out.get("papers") or []:
                p_raw = str(entry.get("pmid") or "").strip()
                p_key = p_raw[5:].strip() if p_raw.upper().startswith("PMID:") else p_raw
                if p_key:
                    mined_by_pmid[p_key] = entry.get("questions") or []

        chunk_with_q = 0
        chunk_no_q = 0
        chunk_dropped = 0
        for p in ready_papers:
            pmid = p["pmid"]
            raw_qs = mined_by_pmid.get(pmid, [])
            verified_qs: list[dict] = []
            for q in raw_qs:
                quote = q.get("discussion_quote")
                if not is_verbatim_quote(quote, p["discussion_text"]):
                    chunk_dropped += 1
                    continue
                verified_qs.append(
                    {
                        "question": q["question"],
                        "discussion_quote": quote,
                        "source_year": q.get("source_year") if q.get("source_year") is not None else p.get("year"),
                    }
                )

            if verified_qs:
                chunk_with_q += 1
            else:
                chunk_no_q += 1

            chunk_outcomes.append(
                {
                    "source_pmid": pmid,
                    "source_issue": p.get("source_issue"),
                    "source_year": p.get("year"),
                    "status": "mined" if verified_qs else "no_questions",
                    "questions": verified_qs,
                }
            )

        total_papers_with_questions += chunk_with_q
        total_papers_no_questions += chunk_no_q
        total_dropped_non_verbatim += chunk_dropped

        if chunk_outcomes:
            try:
                rec_res = record_chunk_outcomes(chunk_outcomes)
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
