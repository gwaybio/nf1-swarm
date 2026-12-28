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
            "oa_only": True,              # only dispatch PMC/ready/local-PDF OA papers
            "queue_oa_only": False,       # False -> open [DIRK] issues for both OA and paywalled cited primaries
            "primary_only": False,        # set True to skip review/guideline issues
            "auto_queue_cited": True,     # dedup & open [DIRK] issues for newly cited primaries
            "auto_queue_questions": False, # optional H7b: record Discussion open_questions & open [QUESTION] issues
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
AUTO_QUEUE_QUESTIONS = bool(args.get("auto_queue_questions", False))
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
        "stages": {},
        "cited_primary_pmids": [],
        "open_questions": [],
        "final_status": "unknown",
    }

    prefetched_path: str | None = None
    try:
        # ── Stage 1: Dirk ──────────────────────────────────────────────────────
        if not local_pdf:
            prefetched_path = await asyncio.to_thread(prefetch_paper_text, pmid)
        dirk_wt = f"/home/gway/repos/nf1-swarm-dirk-i{issue_num}"
        dirk_branch = f"dirk/paper-{pmid}-i{issue_num}"
        if local_pdf:
            fetch_step = (
                f"- LOCAL PDF SUPPLIED (paywalled full text ready on disk): read `{local_pdf}` directly (never commit the PDF). "
                f"First check `pdftotext '{local_pdf}' - | wc -c`: if >= 2000 chars use `uv run python literature/text_cleaner.py --input '{local_pdf}'` "
                f"(or `pdftotext` without `-layout`); if < 2000 chars (image-only scan), run `uv run python literature/text_cleaner.py --input '{local_pdf}' --force-ocr` "
                f"(or render pages via `pdftoppm` + `read_file`) AND set `needs_archie: true` with `archie_reason` noting scanned/OCR PDF so Archie verifies quotes and numbers against page images."
            )
        elif prefetched_path:
            fetch_step = (
                f"- PRE-FETCHED PAPER TEXT READY ON DISK: read `{prefetched_path}` directly (skip re-running `literature/fetcher.py`; "
                f"only fall back to `literature/fetcher.py` or `{REPO / 'literature' / 'paywalled_pdfs'}` if `HAS_FULL_TEXT: False`)."
            )
        else:
            fetch_step = f"- Fetch PMC XML / `literature/fetcher.py` (or check `{REPO / 'literature' / 'paywalled_pdfs'}` if a local PDF exists)."

        open_questions_step = (
            "\n   - Optionally capture any explicit open scientific questions raised in the Discussion/Conclusion into `open_questions` "
            "(each `{question, discussion_quote, source_year}` with a verbatim quote; return `[]` if none)."
            if AUTO_QUEUE_QUESTIONS
            else ""
        )

        dirk_prompt = f"""You are Dirk (nf1-swarm). Read .hermes/profiles/dirk/SOUL.md and .hermes/agentic_harness/skills/role_skills/dirk/nf1-extract-claims/SKILL.md (AGENTS.md is already in your rules; load `references/` only if needed for a review/consensus paper or edge case).

Task: Process GitHub Issue #{issue_num} (PMID:{pmid}, paper_type={paper_type}):
Title: {title}

Steps:
1. Run `gh issue view {issue_num} --comments` to read full details, create an isolated worktree (`scripts/new_worktree.sh dirk {dirk_branch} i{issue_num} --base origin/main`), check `literature/processed.md`/`claims/` for duplicates, and check PubMed XML for `ErratumIn`. Work strictly inside `{dirk_wt}`; NEVER touch `{REPO}`.
2. Read the paper text:
   {fetch_step}
   Extract claims following FETA Stage 1 and DESIGN.md Part A:
   - Primary papers: primary claims (`semantic_triple: null`, `bel_notation: null`, `related_nodes: []`, verbatim `source_quote`, `source_date`, `curation_history` using `date +%F`).
   - Review/guideline papers: secondary lead claims (`source_tier: secondary`, `evidence_type: ECO:0000033`, strength <= 2, verified `cited_pmids`, saved to `claims/secondary/pending_<hex>.json`) plus any adopted consensus recommendations (`ECO:0000034`, strength <= 2, saved to `claims/pending/pending_<hex>.json`).
   - Also extract all cited primary NF1 PMIDs (verified via PubMed) so the workflow can deduplicate and queue them.{open_questions_step}
3. In ONE chained command inside `{dirk_wt}`, validate ONLY your new claim files (`claim_validator.py <your_new_files...>`), run `check_cited_pmids.py` and `check_claim_folders.py`, commit ONLY your new claim files (`claim(dirk): <short title> (PMID {pmid}, issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`; do NOT edit `literature/processed.md`), and push/record/remove the worktree via:
   `uv run python {QUEUE_CLI} push-worktree --worktree {dirk_wt} --remove --record-paper "<ShortCitation>" --record-pmid {pmid} --record-claim-count <N> --record-claim-ids <ids...> --record-date $(date +%F)`

Do NOT run `gh issue comment` (the workflow posts `[Dirk] STATUS:` automatically from your `summary`), do NOT ground entities, do NOT open a PR, do NOT close issue #{issue_num}, and do NOT open new GitHub issues yourself. Return the exact JSON via `finish`."""

        dirk_out = await agent(
            dirk_prompt,
            schema=DIRK_SCHEMA,
            role=f"Dirk #{issue_num} (PMID:{pmid})",
            workspace="inherit",
            model=DIRK_MODEL,
        )
        result["stages"]["dirk"] = dirk_out
        result["cited_primary_pmids"] = dirk_out.get("cited_primary_pmids", [])
        result["open_questions"] = dirk_out.get("open_questions") or []
        await asyncio.to_thread(post_issue_comment, issue_num, "Dirk", dirk_out.get("summary", ""))

        # Unsettled until a stage proves otherwise, so every early exit reports the IDs to retry.
        primary_ids = dirk_out.get("primary_pending_ids", [])
        if primary_ids:
            result["held_claim_ids"] = list(primary_ids)

        if dirk_out["status"] != "ok":
            result["final_status"] = f"dirk_{dirk_out['status']}"
            return result

        if not primary_ids:
            result["final_status"] = "completed_catalogue_or_secondary_only"
            return result

        # ── Stage 2: Otto ──────────────────────────────────────────────────────
        otto_wt = f"/home/gway/repos/nf1-swarm-otto-i{issue_num}"
        otto_branch = f"otto/ground-{pmid}-i{issue_num}"
        ids_csv = ", ".join(primary_ids)
        otto_prompt = f"""You are Otto (nf1-swarm). Read .hermes/profiles/otto/SOUL.md and .hermes/agentic_harness/skills/role_skills/otto/nf1-ground-claims/SKILL.md (AGENTS.md is already in your rules).

Task: FETA Stage-2 grounding for Issue #{issue_num} (PMID:{pmid}, Dirk commit {dirk_out['commit_sha']}).
Ground ONLY these primary pending claim IDs: {ids_csv}
SKIP all `source_tier: secondary` claims.

Steps:
1. Create an isolated worktree (`scripts/new_worktree.sh otto {otto_branch} i{issue_num} --base origin/main`). Work strictly inside `{otto_wt}`; NEVER touch `{REPO}`.
2. Read all listed pending claim files in one batch, then resolve ALL entity names, CURIEs, and RTX-KG2 edge checks in ONE batch CLI call:
   `uv run python scripts/batch_ground_lookup.py --names "<comma-sep entities>" --curies "<comma-sep curies>" --triples "<SUBJ|OBJ,...>"`
   (Use `scripts/identifier_lookups.py` / `scripts/variant_normalizer.py` only for context/variant IDs not covered by `batch_ground_lookup.py`.)
   Leave `semantic_triple: null` / claim-only whenever no Biolink predicate fits cleanly; append `grounded` event with `date +%F`; record ontology versions in `notes`.
3. In ONE chained command inside `{otto_wt}`, validate ONLY your modified claim files (`claim_validator.py <your_files...>`), run `check_claim_folders.py`, commit (`ontology(otto): ground {len(primary_ids)} claims from PMID {pmid} (issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), and push/remove via:
   `uv run python {QUEUE_CLI} push-worktree --worktree {otto_wt} --remove`

Do NOT run `gh issue comment` (the workflow posts `[Otto] STATUS:` automatically from your `summary`), do NOT accept/reject claims, do NOT open a PR, and do NOT close issue #{issue_num}. Return the exact JSON via `finish`."""

        otto_out = await agent(
            otto_prompt,
            schema=OTTO_SCHEMA,
            role=f"Otto #{issue_num} (PMID:{pmid})",
            workspace="inherit",
            model=OTTO_MODEL,
        )
        result["stages"]["otto"] = otto_out
        await asyncio.to_thread(post_issue_comment, issue_num, "Otto", otto_out.get("summary", ""))
        if otto_out["status"] != "ok":
            result["final_status"] = f"otto_{otto_out['status']}"
            return result

        # ── Optional Stage 2.5: Archie ─────────────────────────────────────────
        rey_target_ids = list(primary_ids)
        archie_held_ids: list[str] = []
        archie_verified = False

        if INCLUDE_ARCHIE and dirk_out.get("needs_archie"):
            archie_prompt = f"""You are Archie (nf1-swarm). Read .hermes/profiles/archie/SOUL.md and .hermes/agentic_harness/skills/role_skills/archie/nf1-verify-claims/SKILL.md (AGENTS.md is already in your rules).

Task: Independently verify the flagged claims from Issue #{issue_num} (PMID:{pmid}).
Reason flagged by Dirk: {dirk_out.get('archie_reason', 'erratum or quote/number verification needed')}
{"Local PDF path (for scanned-page verification via pdftoppm + read_file): `" + local_pdf + "`" if local_pdf else ("Pre-fetched paper text path: `" + prefetched_path + "`" if prefetched_path else "")}
Claims: {ids_csv}

Read-only verification: do NOT edit any files, switch branches, or run `gh issue comment` (the workflow posts `[Archie] STATUS:` automatically from your `summary`). Include per-claim verdicts (SUPPORTED, CONTRADICTED, or BLOCKED) with verbatim evidence in `summary`.
Partition EVERY claim ID above cleanly into `supported_ids`, `contradicted_ids`, and `blocked_ids` (no overlap, no omissions; set `status` to `"supported"` if all are supported, `"contradicted"` if any are contradicted, else `"blocked"`). Supported claims will proceed straight to Rey while only contradicted/blocked claims are held for PI review. Return the exact JSON via `finish`."""

            archie_out = await agent(
                archie_prompt,
                schema=ARCHIE_SCHEMA,
                role=f"Archie #{issue_num} (PMID:{pmid})",
                workspace="inherit",
                model=ARCHIE_MODEL,
            )
            result["stages"]["archie"] = archie_out
            supported_ids = archie_out["supported_ids"]
            contradicted_ids = archie_out["contradicted_ids"]
            blocked_ids = archie_out["blocked_ids"]
            gate.check_partition(primary_ids, supported_ids, contradicted_ids, blocked_ids)
            status = "contradicted" if contradicted_ids else "blocked" if blocked_ids else "supported"
            if archie_out["status"] != status:
                raise ValueError("Archie status conflicts with partition")
            await asyncio.to_thread(post_issue_comment, issue_num, "Archie", archie_out.get("summary", ""))

            supported_set = set(supported_ids)
            archie_held_ids = [cid for cid in primary_ids if cid not in supported_set]
            if not supported_ids:
                result["final_status"] = f"archie_{archie_out['status']}_held_for_pi"
                return result

            rey_target_ids = supported_ids
            archie_verified = True

        # ── Stage 3: Rey ───────────────────────────────────────────────────────
        rey_wt = f"/home/gway/repos/nf1-swarm-rey-i{issue_num}"
        rey_branch = f"rey/curate-{pmid}-i{issue_num}"
        rey_ids_csv = ", ".join(rey_target_ids)
        archie_rey_note = ""
        if archie_verified:
            archie_rey_note = (
                f"\nArchie verified these {len(rey_target_ids)} claim(s) as SUPPORTED on issue #{issue_num}: "
                'append `{"event": "verified", "date": "<Archie verification date YYYY-MM-DD>", "agent": "archie"}` to `curation_history` for each.'
            )
            if archie_held_ids:
                archie_rey_note += (
                    f"\nHOLD (do NOT touch, leave in `claims/pending/` for PI review, and do NOT include in `dispositions`) these Archie-disputed/blocked claim IDs: "
                    f"{', '.join(archie_held_ids)}."
                )

        rey_prompt = f"""You are Rey (nf1-swarm). Read .hermes/profiles/rey/SOUL.md and .hermes/agentic_harness/skills/role_skills/rey/nf1-curate-claims/SKILL.md (AGENTS.md is already in your rules).

Task: Stage-3 curation for Issue #{issue_num} (PMID:{pmid}, Otto commit {otto_out['commit_sha']}).
Curate ONLY these grounded primary pending claim IDs: {rey_ids_csv}
SKIP all `source_tier: secondary` claims.{archie_rey_note}

Steps:
1. Create an isolated worktree (`scripts/new_worktree.sh rey {rey_branch} i{issue_num} --base origin/main`). Work strictly inside `{rey_wt}`; NEVER touch `{REPO}`.
2. Read all listed pending claim files in one batch, review each strictly against its verbatim `source_quote` and schema rules, and curate them with the repo's official helpers (`accept_claim` / `reject_claim`, dates from `date +%F`).
3. In ONE chained command inside `{rey_wt}` (do NOT run `pytest`), validate ONLY your curated claim files (`claim_validator.py <your_curated_files...>`), run `check_cited_pmids.py` and `check_claim_folders.py`, commit (`curation(rey): curate {len(rey_target_ids)} claims from PMID {pmid} (issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), and push/remove via:
   `uv run python {QUEUE_CLI} push-worktree --worktree {rey_wt} --remove`

Return one disposition ONLY for each ID in the curation list above ({rey_ids_csv}) — omit any Archie-held IDs — including when status is blocked or skipped; use hold for any ID you did not settle, and keep each reason concise (<=15 words). Use final IDs in accepted_ids/rejected_ids. Any hold requires blocked status; ok requires a curation commit and all listed IDs settled.
Do NOT run `gh issue comment` (the workflow posts `[Rey] STATUS:` automatically from your `summary`), do NOT write to Neo4j (Kim is held per #180), do NOT open a PR, and do NOT close issue #{issue_num}. Return the exact JSON via `finish`."""

        rey_out = await agent(
            rey_prompt,
            schema=REY_SCHEMA,
            role=f"Rey #{issue_num} (PMID:{pmid})",
            workspace="inherit",
            model=REY_MODEL,
        )
        rey_unsettled, problem = gate.review_rey(rey_target_ids, rey_out)
        unsettled = {*archie_held_ids, *rey_unsettled}
        result["held_claim_ids"] = [cid for cid in primary_ids if cid in unsettled]
        if not unsettled:
            del result["held_claim_ids"]
        if problem:
            result["unverified_rey_response"] = rey_out
            raise ValueError(f"Rey response failed review gate: {problem}")
        result["stages"]["rey"] = rey_out
        await asyncio.to_thread(post_issue_comment, issue_num, "Rey", rey_out.get("summary", ""))
        if rey_out["status"] == "ok":
            result["final_status"] = "partial_rey_with_archie_held" if archie_held_ids else "completed_through_rey"
        else:
            result["final_status"] = f"rey_{rey_out['status']}"
        return result

    except Exception as exc:
        result["final_status"] = f"error:{type(exc).__name__}"
        result["error"] = str(exc)
        log(f"ERROR on issue #{issue_num} (PMID:{pmid}): {exc}")
        return result
    finally:
        if prefetched_path:
            Path(prefetched_path).unlink(missing_ok=True)


# ── Main continuous worker pool ────────────────────────────────────────────────
phase("Initialize")
log(
    f"Starting NF1 claim pipeline (sliding worker pool): max_papers={MAX_PAPERS}, concurrency={CONCURRENCY}, "
    f"oa_only={OA_ONLY}, auto_queue_cited={AUTO_QUEUE_CITED}, dry_run={DRY_RUN}, "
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
    if not (AUTO_QUEUE_QUESTIONS and r.get("open_questions")):
        return
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(r["open_questions"], tf, ensure_ascii=False)
        q_input_path = tf.name
    try:
        rec_res = run_question_queue_cli(
            "record-mined",
            "--input", q_input_path,
            "--source-pmid", str(r["pmid"]),
        )
        recorded = rec_res.get("recorded", []) if isinstance(rec_res, dict) else []
        if not recorded:
            return
        q_args = ["queue-questions", "--max-new", str(MAX_NEW_QUESTIONS_PER_PAPER)]
        if _ISSUES_CACHE_PATH is not None and _ISSUES_CACHE_PATH.is_file():
            q_args.extend(["--issues-json", str(_ISSUES_CACHE_PATH)])
        q_res = run_question_queue_cli(*q_args)
        created = q_res.get("created", []) if isinstance(q_res, dict) else []
        total_queued_questions.extend(created)
        log(
            f"  Auto-queue questions from #{r['issue_number']}: "
            f"{len(recorded)} recorded, {len(created)} [QUESTION] issues opened"
        )
    except Exception as exc:
        log(f"  WARNING: Auto-queue questions from #{r['issue_number']} failed (continuing): {exc}")
    finally:
        Path(q_input_path).unlink(missing_ok=True)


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
            if AUTO_QUEUE_CITED and r.get("cited_primary_pmids"):
                _auto_queue_tasks.append(asyncio.create_task(_run_auto_queue_bg(r)))
            if AUTO_QUEUE_QUESTIONS and r.get("open_questions"):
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
