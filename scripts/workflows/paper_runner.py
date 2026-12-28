"""Importable per-paper stage runner for `scripts/workflows/claim_pipeline.py`.

Extracted from `claim_pipeline.py` so both the Antigravity `run_workflow` script
and pytest (`tests/test_review_batch.py`) execute the exact same `process_one_paper`
implementation with explicit typed configuration and injected dependencies —
no `exec()`, no source-string slicing, and no hidden module-level globals.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PaperRunnerConfig:
    """Explicit configuration for running a single paper through Dirk -> Otto -> [Archie] -> Rey."""

    repo: Path
    queue_cli: Path | str = ""
    include_archie: bool = True
    auto_queue_questions: bool = False
    dirk_schema: Any = ""
    otto_schema: Any = ""
    archie_schema: Any = ""
    rey_schema: Any = ""
    dirk_model: str = ""
    otto_model: str = ""
    archie_model: str = ""
    rey_model: str = ""


def _noop_prefetch(_pmid: str) -> str | None:
    return None


def _noop_comment(_issue_num: int, _agent_name: str, _body: str) -> None:
    return None


def _noop_log(*_args: Any) -> None:
    return None


async def process_one_paper(
    item: dict[str, Any],
    *,
    cfg: PaperRunnerConfig,
    agent: Callable[..., Awaitable[dict[str, Any]]],
    gate: Any,
    prefetch_paper_text: Callable[[str], str | None] = _noop_prefetch,
    post_issue_comment: Callable[[int, str, str], None] = _noop_comment,
    log: Callable[..., None] = _noop_log,
) -> dict[str, Any]:
    """Run one paper through Dirk -> Otto -> [Archie] -> Rey with review-gate enforcement."""
    issue_num = item["issue_number"]
    pmid = item["pmid"]
    paper_type = item["paper_type"]
    title = item["title"]
    local_pdf = item.get("local_pdf")

    result: dict[str, Any] = {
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
                f"only fall back to `literature/fetcher.py` or `{cfg.repo / 'literature' / 'paywalled_pdfs'}` if `HAS_FULL_TEXT: False`)."
            )
        else:
            fetch_step = f"- Fetch PMC XML / `literature/fetcher.py` (or check `{cfg.repo / 'literature' / 'paywalled_pdfs'}` if a local PDF exists)."

        open_questions_step = (
            "\n   - Optionally capture any explicit open scientific questions raised in the Discussion/Conclusion into `open_questions` "
            "(each `{question, discussion_quote, source_year}` with a verbatim quote; return `[]` if none)."
            if cfg.auto_queue_questions
            else ""
        )

        dirk_prompt = f"""You are Dirk (nf1-swarm). Read .hermes/profiles/dirk/SOUL.md and .hermes/agentic_harness/skills/role_skills/dirk/nf1-extract-claims/SKILL.md (AGENTS.md is already in your rules; load `references/` only if needed for a review/consensus paper or edge case).

Task: Process GitHub Issue #{issue_num} (PMID:{pmid}, paper_type={paper_type}):
Title: {title}

Steps:
1. Run `gh issue view {issue_num} --comments` to read full details, create an isolated worktree (`scripts/new_worktree.sh dirk {dirk_branch} i{issue_num} --base origin/main`), check `literature/processed.md`/`claims/` for duplicates, and check PubMed XML for `ErratumIn`. Work strictly inside `{dirk_wt}`; NEVER touch `{cfg.repo}`.
2. Read the paper text:
   {fetch_step}
   Extract claims following FETA Stage 1 and DESIGN.md Part A:
   - Primary papers: primary claims (`semantic_triple: null`, `bel_notation: null`, `related_nodes: []`, verbatim `source_quote`, `source_date`, `curation_history` using `date +%F`).
   - Review/guideline papers: secondary lead claims (`source_tier: secondary`, `evidence_type: ECO:0000033`, strength <= 2, verified `cited_pmids`, saved to `claims/secondary/pending_<hex>.json`) plus any adopted consensus recommendations (`ECO:0000034`, strength <= 2, saved to `claims/pending/pending_<hex>.json`).
   - Also extract all cited primary NF1 PMIDs (verified via PubMed) so the workflow can deduplicate and queue them.{open_questions_step}
3. In ONE chained command inside `{dirk_wt}`, validate ONLY your new claim files (`claim_validator.py <your_new_files...>`), run `check_cited_pmids.py` and `check_claim_folders.py`, commit ONLY your new claim files (`claim(dirk): <short title> (PMID {pmid}, issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`; do NOT edit `literature/processed.md`), and push/record/remove the worktree via:
   `uv run python {cfg.queue_cli} push-worktree --worktree {dirk_wt} --remove --record-paper "<ShortCitation>" --record-pmid {pmid} --record-claim-count <N> --record-claim-ids <ids...> --record-date $(date +%F)`

Do NOT run `gh issue comment` (the workflow posts `[Dirk] STATUS:` automatically from your `summary`), do NOT ground entities, do NOT open a PR, do NOT close issue #{issue_num}, and do NOT open new GitHub issues yourself. Return the exact JSON via `finish`."""

        dirk_out = await agent(
            dirk_prompt,
            schema=cfg.dirk_schema,
            role=f"Dirk #{issue_num} (PMID:{pmid})",
            workspace="inherit",
            model=cfg.dirk_model,
        )
        result["stages"]["dirk"] = dirk_out
        result["cited_primary_pmids"] = dirk_out.get("cited_primary_pmids", [])
        result["open_questions"] = dirk_out.get("open_questions") or []
        dirk_summary = dirk_out.get("summary", "")
        if cfg.auto_queue_questions and result["open_questions"]:
            dirk_summary = (
                f"{dirk_summary}\nDiscussion questions mined: "
                f"{len(result['open_questions'])} -> questions/backlog.jsonl"
            )
        await asyncio.to_thread(post_issue_comment, issue_num, "Dirk", dirk_summary)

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
1. Create an isolated worktree (`scripts/new_worktree.sh otto {otto_branch} i{issue_num} --base origin/main`). Work strictly inside `{otto_wt}`; NEVER touch `{cfg.repo}`.
2. Read all listed pending claim files in one batch, then resolve ALL entity names, CURIEs, and RTX-KG2 edge checks in ONE batch CLI call:
   `uv run python scripts/batch_ground_lookup.py --names "<comma-sep entities>" --curies "<comma-sep curies>" --triples "<SUBJ|OBJ,...>"`
   (Use `scripts/identifier_lookups.py` / `scripts/variant_normalizer.py` only for context/variant IDs not covered by `batch_ground_lookup.py`.)
   Leave `semantic_triple: null` / claim-only whenever no Biolink predicate fits cleanly; append `grounded` event with `date +%F`; record ontology versions in `notes`.
3. In ONE chained command inside `{otto_wt}`, validate ONLY your modified claim files (`claim_validator.py <your_files...>`), run `check_claim_folders.py`, commit (`ontology(otto): ground {len(primary_ids)} claims from PMID {pmid} (issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), and push/remove via:
   `uv run python {cfg.queue_cli} push-worktree --worktree {otto_wt} --remove`

Do NOT run `gh issue comment` (the workflow posts `[Otto] STATUS:` automatically from your `summary`), do NOT accept/reject claims, do NOT open a PR, and do NOT close issue #{issue_num}. Return the exact JSON via `finish`."""

        otto_out = await agent(
            otto_prompt,
            schema=cfg.otto_schema,
            role=f"Otto #{issue_num} (PMID:{pmid})",
            workspace="inherit",
            model=cfg.otto_model,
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

        if cfg.include_archie and dirk_out.get("needs_archie"):
            archie_prompt = f"""You are Archie (nf1-swarm). Read .hermes/profiles/archie/SOUL.md and .hermes/agentic_harness/skills/role_skills/archie/nf1-verify-claims/SKILL.md (AGENTS.md is already in your rules).

Task: Independently verify the flagged claims from Issue #{issue_num} (PMID:{pmid}).
Reason flagged by Dirk: {dirk_out.get('archie_reason', 'erratum or quote/number verification needed')}
{"Local PDF path (for scanned-page verification via pdftoppm + read_file): `" + local_pdf + "`" if local_pdf else ("Pre-fetched paper text path: `" + prefetched_path + "`" if prefetched_path else "")}
Claims: {ids_csv}

Read-only verification: do NOT edit any files, switch branches, or run `gh issue comment` (the workflow posts `[Archie] STATUS:` automatically from your `summary`). Include per-claim verdicts (SUPPORTED, CONTRADICTED, or BLOCKED) with verbatim evidence in `summary`.
Partition EVERY claim ID above cleanly into `supported_ids`, `contradicted_ids`, and `blocked_ids` (no overlap, no omissions; set `status` to `"supported"` if all are supported, `"contradicted"` if any are contradicted, else `"blocked"`). Supported claims will proceed straight to Rey while only contradicted/blocked claims are held for PI review. Return the exact JSON via `finish`."""

            archie_out = await agent(
                archie_prompt,
                schema=cfg.archie_schema,
                role=f"Archie #{issue_num} (PMID:{pmid})",
                workspace="inherit",
                model=cfg.archie_model,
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
1. Create an isolated worktree (`scripts/new_worktree.sh rey {rey_branch} i{issue_num} --base origin/main`). Work strictly inside `{rey_wt}`; NEVER touch `{cfg.repo}`.
2. Read all listed pending claim files in one batch, review each strictly against its verbatim `source_quote` and schema rules, and curate them with the repo's official helpers (`accept_claim` / `reject_claim`, dates from `date +%F`).
3. In ONE chained command inside `{rey_wt}` (do NOT run `pytest`), validate ONLY your curated claim files (`claim_validator.py <your_curated_files...>`), run `check_cited_pmids.py` and `check_claim_folders.py`, commit (`curation(rey): curate {len(rey_target_ids)} claims from PMID {pmid} (issue #{issue_num})` with `Co-authored-by: Gregory Way <gregory.way@gmail.com>`), and push/remove via:
   `uv run python {cfg.queue_cli} push-worktree --worktree {rey_wt} --remove`

Return one disposition ONLY for each ID in the curation list above ({rey_ids_csv}) — omit any Archie-held IDs — including when status is blocked or skipped; use hold for any ID you did not settle, and keep each reason concise (<=15 words). Use final IDs in accepted_ids/rejected_ids. Any hold requires blocked status; ok requires a curation commit and all listed IDs settled.
Do NOT run `gh issue comment` (the workflow posts `[Rey] STATUS:` automatically from your `summary`), do NOT write to the knowledge graph (Kim rebuilds LadybugDB separately), do NOT open a PR, and do NOT close issue #{issue_num}. Return the exact JSON via `finish`."""

        rey_out = await agent(
            rey_prompt,
            schema=cfg.rey_schema,
            role=f"Rey #{issue_num} (PMID:{pmid})",
            workspace="inherit",
            model=cfg.rey_model,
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
