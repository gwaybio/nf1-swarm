#!/usr/bin/env python3
"""Deterministic queue, deduplication, and safe worktree-push CLI for the NF1 claim pipeline.

Used both interactively from the terminal and by Antigravity's `run_workflow`
orchestrator (`scripts/workflows/claim_pipeline.py`). Handles every non-LLM step
deterministically:

  - list-ready:        find open [DIRK] issues not yet processed, filtered by OA/ready
  - dedup-check:       check candidate PMIDs against claims/, processed.md, queue.md, and GitHub issues
  - queue-cited:       verify new cited primary PMIDs via PubMed and open deduped [DIRK] issues
  - record-processed:  idempotently append a paper row to literature/processed.md
  - log-run:           append a reproducible run record to logs/claim_pipeline_runs_log.jsonl
                       (and optionally commit + push it cleanly via an isolated Graude worktree)
  - push-worktree:     serialize fetch -> rebase origin/main -> push HEAD:main across parallel worktrees
                       (using a shared flock, never --force or --no-verify) and optionally remove the worktree
"""
from __future__ import annotations

import argparse
import fcntl
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUN_LOG_REL = Path("logs") / "claim_pipeline_runs_log.jsonl"
DEFAULT_REMOTE = "origin"
DEFAULT_TARGET_BRANCH = "main"
DEFAULT_FETCH_TIMEOUT_SECONDS = 30
DEFAULT_ISSUE_FETCH_LIMIT = 10000
_REMOTE_CLAIM_PATHS = (
    "claims/pending",
    "claims/secondary",
    "claims/accepted",
    "claims/rejected",
)
_REMOTE_DEDUP_PATHS = (
    *_REMOTE_CLAIM_PATHS,
    "literature/processed.md",
    "literature/queue.md",
)
PMID_RE = re.compile(r"\bPMID[:\s]+(\d{5,9})\b", re.IGNORECASE)
HEADER_PMID_RE = re.compile(r"###\s+PMID\s*\n+\s*(?:PMID:)?(\d{5,9})\b", re.IGNORECASE)
PLAIN_PMID_RE = re.compile(r"^(\d{5,9})$")
LOCAL_PDF_PMID_RE = re.compile(r"^PMID(\d{5,9})(?:[_\-. ]|$)", re.IGNORECASE)


def collect_local_pdfs(repo_root: Path) -> dict[str, Path]:
    """Map numeric PMID -> local PDF path in `literature/paywalled_pdfs/` (prefers non-_dup files)."""
    pdf_dir = repo_root / "literature" / "paywalled_pdfs"
    if not pdf_dir.is_dir():
        return {}
    found: dict[str, Path] = {}
    for p in sorted(pdf_dir.glob("*.pdf")):
        m = LOCAL_PDF_PMID_RE.match(p.stem)
        if not m:
            continue
        pmid = m.group(1)
        is_dup = p.stem.lower().endswith("_dup")
        if pmid not in found or (not is_dup and found[pmid].stem.lower().endswith("_dup")):
            found[pmid] = p.resolve()
    return found


def normalize_pmid(raw: str) -> str:
    """Strip optional 'PMID:' prefix and whitespace, returning digits only."""
    s = str(raw).strip()
    if s.upper().startswith("PMID:"):
        s = s[5:].strip()
    return s


def extract_pmid_from_issue(issue: dict[str, Any]) -> str | None:
    """Extract a PubMed ID from a GitHub issue's title or body."""
    title = issue.get("title") or ""
    body = issue.get("body") or ""
    for pattern, text in (
        (PMID_RE, title),
        (HEADER_PMID_RE, body),
        (PMID_RE, body),
    ):
        m = pattern.search(text)
        if m:
            return m.group(1)
    return None


def _extract_source_pmid_from_json_bytes(raw: bytes) -> str | None:
    """Parse `source_pmid` from raw claim JSON bytes, returning digits only or None."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    sp = data.get("source_pmid")
    if not sp:
        return None
    pmid = normalize_pmid(str(sp))
    return pmid if pmid.isdigit() else None


def _is_git_repo_root(repo_root: Path) -> bool:
    """Return True only when `repo_root` is itself the top-level directory of a git checkout."""
    if not repo_root.is_dir():
        return False
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if res.returncode != 0 or not res.stdout.strip():
        return False
    try:
        return Path(res.stdout.strip()).resolve() == repo_root.resolve()
    except OSError:
        return False


def _best_effort_fetch_ref(
    repo_root: Path,
    remote: str = DEFAULT_REMOTE,
    branch: str = DEFAULT_TARGET_BRANCH,
    timeout: int = DEFAULT_FETCH_TIMEOUT_SECONDS,
) -> bool:
    """Quietly fetch `<remote> <branch>` if `repo_root` is a git repo with `<remote>` configured."""
    if not _is_git_repo_root(repo_root):
        return False
    try:
        has_remote = subprocess.run(
            ["git", "remote", "get-url", remote],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=10,
        )
        if has_remote.returncode != 0:
            return False
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        res = subprocess.run(
            ["git", "fetch", remote, branch, "--quiet"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            env=env,
            timeout=timeout,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _collect_git_ref_state(
    repo_root: Path,
    ref: str = f"{DEFAULT_REMOTE}/{DEFAULT_TARGET_BRANCH}",
    paths: tuple[str, ...] = _REMOTE_DEDUP_PATHS,
) -> tuple[dict[str, set[str]], set[str], set[str]]:
    """Read claim source_pmids, processed.md PMIDs, and queue.md PMIDs from a git ref."""
    claim_map: dict[str, set[str]] = {}
    processed_set: set[str] = set()
    queue_set: set[str] = set()

    if not _is_git_repo_root(repo_root):
        return claim_map, processed_set, queue_set

    try:
        verify = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=10,
        )
        if verify.returncode != 0:
            return claim_map, processed_set, queue_set

        ls_res = subprocess.run(
            ["git", "ls-tree", "--name-only", ref, "--", *paths],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
        if ls_res.returncode != 0:
            return claim_map, processed_set, queue_set
        existing_paths = [ln.strip() for ln in ls_res.stdout.splitlines() if ln.strip()]
        if not existing_paths:
            return claim_map, processed_set, queue_set

        arch = subprocess.run(
            ["git", "archive", "--format=tar", ref, "--", *existing_paths],
            cwd=repo_root,
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=60,
        )
        if arch.returncode != 0 or not arch.stdout:
            return claim_map, processed_set, queue_set
    except (OSError, subprocess.SubprocessError):
        return claim_map, processed_set, queue_set

    try:
        with tarfile.open(fileobj=io.BytesIO(arch.stdout), mode="r:") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                rel = PurePosixPath(member.name)
                parts = rel.parts
                extracted = tf.extractfile(member)
                if extracted is None:
                    continue
                raw = extracted.read()
                if (
                    len(parts) == 3
                    and parts[0] == "claims"
                    and parts[1] in ("pending", "secondary", "accepted", "rejected")
                    and rel.suffix == ".json"
                ):
                    pmid = _extract_source_pmid_from_json_bytes(raw)
                    if pmid:
                        claim_map.setdefault(pmid, set()).add(rel.as_posix())
                elif rel.as_posix() == "literature/processed.md":
                    processed_set.update(
                        collect_markdown_pmids_from_text(raw.decode("utf-8", errors="replace"))
                    )
                elif rel.as_posix() == "literature/queue.md":
                    queue_set.update(
                        collect_markdown_pmids_from_text(raw.decode("utf-8", errors="replace"))
                    )
    except tarfile.TarError:
        return claim_map, processed_set, queue_set

    return claim_map, processed_set, queue_set


def _collect_local_claim_source_pmids(repo_root: Path) -> dict[str, set[str]]:
    """Map numeric source_pmid -> set of relative claim paths in the local working tree."""
    found: dict[str, set[str]] = {}
    for folder in ("pending", "secondary", "accepted", "rejected"):
        d = repo_root / "claims" / folder
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                raw = p.read_bytes()
            except OSError:
                continue
            pmid = _extract_source_pmid_from_json_bytes(raw)
            if pmid:
                found.setdefault(pmid, set()).add(p.relative_to(repo_root).as_posix())
    return found


def _collect_repo_pmid_state(
    repo_root: Path,
    *,
    fetch: bool = True,
    remote: str = DEFAULT_REMOTE,
    target_branch: str = DEFAULT_TARGET_BRANCH,
) -> tuple[dict[str, list[str]], set[str], set[str]]:
    """Return `(claim_map, processed_set, queue_set)` unioning `<remote>/<target_branch>` and local files."""
    if fetch:
        _best_effort_fetch_ref(repo_root, remote=remote, branch=target_branch)

    remote_claims, remote_processed, remote_queue = _collect_git_ref_state(
        repo_root, ref=f"{remote}/{target_branch}"
    )
    local_claims = _collect_local_claim_source_pmids(repo_root)
    local_processed = collect_markdown_pmids(repo_root / "literature" / "processed.md")
    local_queue = collect_markdown_pmids(repo_root / "literature" / "queue.md")

    merged_claims: dict[str, set[str]] = {
        pmid: set(paths) for pmid, paths in remote_claims.items()
    }
    for pmid, paths in local_claims.items():
        merged_claims.setdefault(pmid, set()).update(paths)

    claim_map: dict[str, list[str]] = {
        pmid: sorted(paths) for pmid, paths in merged_claims.items()
    }
    return claim_map, remote_processed | local_processed, remote_queue | local_queue


def collect_claim_source_pmids(
    repo_root: Path,
    *,
    fetch: bool = True,
    remote: str = DEFAULT_REMOTE,
    target_branch: str = DEFAULT_TARGET_BRANCH,
) -> dict[str, list[str]]:
    """Map numeric source_pmid -> list of claim paths across pending/accepted/rejected (origin/main + local)."""
    if fetch:
        _best_effort_fetch_ref(repo_root, remote=remote, branch=target_branch)
    remote_claims, _, _ = _collect_git_ref_state(
        repo_root,
        ref=f"{remote}/{target_branch}",
        paths=_REMOTE_CLAIM_PATHS,
    )
    local_claims = _collect_local_claim_source_pmids(repo_root)
    merged: dict[str, set[str]] = {pmid: set(paths) for pmid, paths in remote_claims.items()}
    for pmid, paths in local_claims.items():
        merged.setdefault(pmid, set()).update(paths)
    return {pmid: sorted(paths) for pmid, paths in merged.items()}


def collect_markdown_pmids_from_text(text: str) -> set[str]:
    """Collect numeric PMIDs mentioned in markdown text (processed.md or queue.md)."""
    pmids: set[str] = set()
    for m in PMID_RE.finditer(text):
        pmids.add(m.group(1))
    # Table rows in literature/processed.md: | Paper | 25074460 | ... |
    for line in text.splitlines():
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2:
                candidate = normalize_pmid(cells[1])
                if PLAIN_PMID_RE.match(candidate):
                    pmids.add(candidate)
    return pmids


def collect_markdown_pmids(path: Path) -> set[str]:
    """Collect numeric PMIDs mentioned in a markdown file (processed.md or queue.md)."""
    if not path.is_file():
        return set()
    return collect_markdown_pmids_from_text(path.read_text(encoding="utf-8"))


def fetch_github_issues(
    repo_root: Path,
    state: str = "all",
    label: str | None = None,
    limit: int = DEFAULT_ISSUE_FETCH_LIMIT,
    issues_json: Path | None = None,
) -> list[dict[str, Any]]:
    """Load GitHub issues via `gh issue list` (or from a local JSON file for offline tests)."""
    if issues_json is not None:
        return json.loads(issues_json.read_text(encoding="utf-8"))
    cmd = [
        "gh", "issue", "list",
        "--state", state,
        "--limit", str(limit),
        "--json", "number,title,state,labels,body,url",
    ]
    if label:
        cmd.extend(["--label", label])
    res = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def collect_issue_pmids(issues: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Map numeric PMID -> list of GitHub issues mentioning it in title or body."""
    by_pmid: dict[str, list[dict[str, Any]]] = {}
    for iss in issues:
        blob = f"{iss.get('title') or ''}\n{iss.get('body') or ''}"
        seen: set[str] = set()
        for pat in (HEADER_PMID_RE, PMID_RE):
            for m in pat.finditer(blob):
                seen.add(m.group(1))
        for pmid in seen:
            by_pmid.setdefault(pmid, []).append(
                {
                    "number": iss["number"],
                    "state": iss.get("state", ""),
                    "title": iss.get("title", ""),
                }
            )
    return by_pmid


def dedup_pmids(
    pmids: list[str],
    repo_root: Path,
    issues: list[dict[str, Any]] | None = None,
    *,
    fetch: bool = True,
) -> dict[str, Any]:
    """Classify candidate PMIDs as `new` or `duplicate` with exact provenance reasons."""
    norm_pmids = []
    seen_input: set[str] = set()
    for raw in pmids:
        p = normalize_pmid(raw)
        if p and p not in seen_input:
            seen_input.add(p)
            norm_pmids.append(p)

    claim_map, processed_set, queue_set = _collect_repo_pmid_state(repo_root, fetch=fetch)
    issue_map = collect_issue_pmids(issues) if issues is not None else {}

    new_pmids: list[str] = []
    duplicates: list[dict[str, Any]] = []
    for pmid in norm_pmids:
        reasons: list[str] = []
        if pmid in claim_map:
            reasons.append(f"in_claims:{len(claim_map[pmid])}")
        if pmid in processed_set:
            reasons.append("in_processed_md")
        if pmid in queue_set:
            reasons.append("in_queue_md")
        if pmid in issue_map:
            nums = ",".join(f"#{i['number']}({i['state']})" for i in issue_map[pmid])
            reasons.append(f"in_github_issue:{nums}")
        if reasons:
            duplicates.append({"pmid": pmid, "reasons": reasons})
        else:
            new_pmids.append(pmid)

    return {
        "checked": len(norm_pmids),
        "new": new_pmids,
        "duplicates": duplicates,
    }


_BLOCKED_ISSUE_LABELS = frozenset({"needs-pdf", "blocked"})
_NEEDS_PDF_SUMMARY_RE = re.compile(
    r"\b(?:full[\s-]?text|unavailable|local\s+pdf|paywalled_pdfs|paywall(?:ed)?|no\s+abstract|xml\s+disallowed|not\s+open\s+access)\b",
    re.IGNORECASE,
)


def _issue_label_names(issue: dict[str, Any]) -> set[str]:
    return {
        (l["name"].lower() if isinstance(l, dict) else str(l).lower())
        for l in issue.get("labels", [])
    }


def _issue_is_oa_ready(issue: dict[str, Any]) -> bool:
    """Return True if a [DIRK] issue is OA/PMC/Unpaywall-ready or explicitly carries the `ready` label."""
    labels = _issue_label_names(issue)
    if labels & _BLOCKED_ISSUE_LABELS:
        return False
    if "ready" in labels:
        return True
    title = (issue.get("title") or "").upper()
    body = (issue.get("body") or "").upper()
    if "PAYWALL" in title or "PUBLISHER-OA" in title or "FULL TEXT STATUS: NOT READY" in body or "**FULL TEXT STATUS:** NOT READY" in body:
        return False
    if (
        "PMC" in body
        or "UNPAYWALL PDF:" in body
        or "— OA" in title
        or "- OA" in title
        or "FULL TEXT STATUS: READY" in body
        or "**FULL TEXT STATUS:** READY" in body
    ):
        return True
    return False


def _issue_paper_type(issue: dict[str, Any]) -> str:
    labels = _issue_label_names(issue)
    body = (issue.get("body") or "").lower()
    if "review" in labels or "review / guideline" in body or "paper type: review" in body:
        return "review"
    return "primary"


def list_ready_issues(
    repo_root: Path,
    issues: list[dict[str, Any]],
    limit: int = 20,
    oa_only: bool = True,
    include_reviews: bool = True,
    only_issues: set[int] | None = None,
    *,
    fetch: bool = True,
) -> list[dict[str, Any]]:
    """Filter open [DIRK] paper issues to unprocessed, ready candidates (PMC OA, `ready` label, or local PDF)."""
    claim_map, processed_set, _ = _collect_repo_pmid_state(repo_root, fetch=fetch)
    local_pdfs = collect_local_pdfs(repo_root)

    ready: list[dict[str, Any]] = []
    seen_pmids: set[str] = set()
    for iss in sorted(issues, key=lambda x: int(x["number"])):
        if (iss.get("state") or "OPEN").upper() != "OPEN":
            continue
        num = int(iss["number"])
        if only_issues and num not in only_issues:
            continue
        title = iss.get("title") or ""
        if not title.upper().startswith("[DIRK]"):
            continue
        pmid = extract_pmid_from_issue(iss)
        if not pmid:
            continue
        norm_pmid = normalize_pmid(pmid)
        if norm_pmid in claim_map or norm_pmid in processed_set or norm_pmid in seen_pmids:
            continue
        paper_type = _issue_paper_type(iss)
        if not include_reviews and paper_type == "review":
            continue
        local_pdf = local_pdfs.get(norm_pmid)
        labels = _issue_label_names(iss)
        if (labels & _BLOCKED_ISSUE_LABELS) and local_pdf is None:
            continue
        oa_ready = _issue_is_oa_ready(iss) or (local_pdf is not None)
        if oa_only and not oa_ready:
            continue
        seen_pmids.add(norm_pmid)
        ready.append(
            {
                "issue_number": num,
                "pmid": norm_pmid,
                "title": title,
                "paper_type": paper_type,
                "oa_ready": oa_ready,
                "local_pdf": str(local_pdf) if local_pdf is not None else None,
                "url": iss.get("url", ""),
            }
        )
        if len(ready) >= limit:
            break
    return ready


def format_dirk_issue(
    meta: dict[str, Any],
    source_issue: int | None = None,
) -> tuple[str, str, str]:
    """Return (issue_title, issue_body, access_tag) matching .github/ISSUE_TEMPLATE/paper_read.yml."""
    pmid = normalize_pmid(meta["pmid"])
    title = (meta.get("title") or "").rstrip(".")
    journal = meta.get("journal") or "Unknown journal"
    year = meta.get("year") or "n.d."
    doi = meta.get("doi") or "none"
    pmcid = meta.get("pmcid")
    authors_list = meta.get("authors") or []
    authors = ", ".join(authors_list) + (" et al." if len(authors_list) >= 3 else "")
    if not authors:
        authors = "Unknown authors"

    unpaywall_pdf_url = meta.get("unpaywall_pdf_url")
    pmc_oa = meta.get("pmc_open_access", True)
    if pmcid and pmc_oa is not False:
        access_tag = "OA"
        ft_status = f"READY — PMC full text confirmed ({pmcid}, https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}/)"
        source = "PubMed / PMC"
    elif unpaywall_pdf_url:
        access_tag = "OA"
        ft_status = f"READY — Unpaywall OA PDF verified (Unpaywall PDF: {unpaywall_pdf_url})"
        source = "Unpaywall OA PDF"
    else:
        access_tag = "PAYWALLED"
        if pmcid:
            ft_status = (
                f"NOT READY — {pmcid} is not in the downloadable PMC Open Access subset (XML disallowed). "
                "Dirk waits for the ready label or PDF in literature/paywalled_pdfs/."
            )
        else:
            ft_status = "NOT READY — Not in PMC (paywalled or publisher-hosted). Dirk waits for the ready label or PDF in literature/paywalled_pdfs/."
        source = "PDF upload"

    provenance = (
        f"Auto-queued from cited primary literature in issue #{source_issue}."
        if source_issue is not None
        else "Queued via claim_pipeline_queue.py."
    )
    issue_title = f"[DIRK] Read: {authors} ({year}) — {journal} — PMID:{pmid} — {access_tag}"
    body = f"""### Paper title

{title}

### PMID

{pmid}

### DOI

{doi}

### Source

{source}

### Paper type

Primary research: extract claims

### Priority

Normal: standard queue

### Focus (optional)

{provenance}

**Full text status:** {ft_status}

### Directed by

Graude

### Dirk checklist

- [ ] Check `literature/processed.md` — paper not already read
- [ ] Fetch full text (PMC preferred) or wait for `ready` label / PDF if paywalled
- [ ] PRIMARY ONLY: extract all relevant NF1 claims, each with a verbatim `source_quote`
- [ ] PRIMARY ONLY: assign `evidence_strength` per `scientific-governance/scientific-claim-rules/evidence_rubric.yaml`
- [ ] PRIMARY ONLY: ID from `generate_pending_id()` (`scripts/reserve_claim_id.py`), save as `claims/pending/pending_<hex>.json`, `semantic_triple` null (Otto grounds)
- [ ] Run `uv run python scientific-governance/claim-validation-harness/claim_validator.py` — all PASS
- [ ] Commit with message: `claim(dirk): short title`
- [ ] Update `literature/processed.md` with paper + claim IDs
- [ ] Comment on this issue (`[Dirk] STATUS:`) with claim IDs extracted
"""
    return issue_title, body, access_tag


def check_pmc_open_access(pmcid: str, *, timeout: float = 10.0) -> bool | None:
    """Return True if `pmcid` is in the downloadable PMC Open Access subset, False if not, or None on network error."""
    raw = str(pmcid or "").strip().upper()
    if not raw:
        return False
    norm = raw if raw.startswith("PMC") else f"PMC{raw}"
    import requests  # noqa: PLC0415

    # Primary: NCBI E-utilities esearch on db=pmc with the Open Access subset filter
    try:
        resp = requests.get(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
            params={
                "db": "pmc",
                "term": f'{norm}[accn] AND "open access"[filter]',
                "retmode": "json",
                "email": "nf1-swarm@example.org",
                "tool": "nf1-swarm",
            },
            timeout=timeout,
        )
        if resp.status_code == 200:
            count_raw = (resp.json().get("esearchresult") or {}).get("count")
            if count_raw is not None:
                return int(count_raw) > 0
    except Exception:
        pass

    # Secondary fallback: Europe PMC lite search isOpenAccess flag
    try:
        resp = requests.get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": f"PMCID:{norm}", "format": "json", "resultType": "lite"},
            timeout=timeout,
        )
        if resp.status_code == 200:
            results = (resp.json().get("resultList") or {}).get("result") or []
            if results:
                return any(
                    isinstance(item, dict) and str(item.get("isOpenAccess", "")).upper() == "Y"
                    for item in results
                )
    except Exception:
        pass

    return None


def is_needs_pdf_block_summary(summary: str | None) -> bool:
    """Return True when a dirk_blocked summary indicates missing/unavailable full text or abstract."""
    if not summary:
        return False
    return bool(_NEEDS_PDF_SUMMARY_RE.search(str(summary)))


def maybe_label_needs_pdf(
    issue_number: int,
    summary: str | None,
    *,
    repo_root: Path = REPO_ROOT,
    final_status: str = "dirk_blocked",
    runner: Any = None,
) -> bool:
    """Best-effort apply label `needs-pdf` when Dirk is blocked by unavailable full text/abstract."""
    if final_status != "dirk_blocked" or not is_needs_pdf_block_summary(summary):
        return False
    run_fn = runner or subprocess.run
    try:
        res = run_fn(
            ["gh", "issue", "edit", str(issue_number), "--add-label", "needs-pdf"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        return getattr(res, "returncode", 1) == 0
    except Exception:
        return False


def _default_unpaywall_verified_pdf(doi: str) -> str | None:
    """Resolve DOI via Unpaywall and verify the returned PDF URL serves `%PDF-` magic bytes."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from literature.fetcher import lookup_unpaywall_pdf_url, verify_pdf_url  # noqa: PLC0415

    pdf_url = lookup_unpaywall_pdf_url(doi)
    if pdf_url and verify_pdf_url(pdf_url):
        return pdf_url
    return None


def queue_cited_pmids(
    pmids: list[str],
    repo_root: Path,
    source_issue: int | None = None,
    max_new: int = 25,
    oa_only: bool = False,
    dry_run: bool = False,
    issues: list[dict[str, Any]] | None = None,
    verifier: Any = None,
    unpaywall_resolver: Any = None,
    pmc_oa_checker: Any = None,
    sleep_seconds: float = 0.4,
    *,
    fetch: bool = True,
) -> dict[str, Any]:
    """Deduplicate, PubMed-verify, PMC-OA/Unpaywall-check, and open [DIRK] issues for newly cited primary PMIDs."""
    dedup = dedup_pmids(pmids, repo_root=repo_root, issues=issues, fetch=fetch)
    if verifier is None:
        sys.path.insert(0, str(repo_root))
        from scripts.verify_paper import verify_pmid  # noqa: PLC0415
        verifier = verify_pmid
    if unpaywall_resolver is None:
        unpaywall_resolver = _default_unpaywall_verified_pdf
    if pmc_oa_checker is None:
        pmc_oa_checker = check_pmc_open_access

    created: list[dict[str, Any]] = []
    skipped_errors: list[dict[str, Any]] = []
    skipped_non_oa: list[str] = []

    for pmid in dedup["new"]:
        if len(created) >= max_new:
            break
        meta = verifier(pmid)
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)
        if not meta or meta.get("error"):
            skipped_errors.append({"pmid": pmid, "error": (meta or {}).get("error", "lookup failed")})
            continue
        pmc_is_oa = False
        if meta.get("pmcid"):
            if "pmc_open_access" in meta and meta["pmc_open_access"] is not None:
                pmc_oa_result: bool | None = bool(meta["pmc_open_access"])
            else:
                try:
                    pmc_oa_result = pmc_oa_checker(meta["pmcid"])
                except Exception:
                    pmc_oa_result = None
            if pmc_oa_result is False:
                meta = {**meta, "pmc_open_access": False}
                pmc_is_oa = False
            else:
                # True (confirmed OA subset) or None (network failure -> clean fallback)
                meta = {**meta, "pmc_open_access": True if pmc_oa_result is True else None}
                pmc_is_oa = True
        if not pmc_is_oa and meta.get("doi"):
            try:
                upw_url = unpaywall_resolver(meta["doi"])
            except Exception:
                upw_url = None
            if upw_url:
                meta = {**meta, "unpaywall_pdf_url": upw_url}
        if oa_only and not (pmc_is_oa or meta.get("unpaywall_pdf_url")):
            skipped_non_oa.append(pmid)
            continue

        issue_title, body, access_tag = format_dirk_issue(meta, source_issue=source_issue)
        if dry_run:
            created.append(
                {
                    "pmid": pmid,
                    "access": access_tag,
                    "title": issue_title,
                    "dry_run": True,
                }
            )
            continue

        with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as tf:
            tf.write(body)
            tf_path = tf.name
        try:
            res = subprocess.run(
                [
                    "gh", "issue", "create",
                    "--title", issue_title,
                    "--label", "paper,dirk,pending",
                    "--body-file", tf_path,
                ],
                cwd=repo_root,
                capture_output=True,
                text=True,
                check=True,
            )
            url = res.stdout.strip().splitlines()[-1]
            created.append({"pmid": pmid, "access": access_tag, "title": issue_title, "url": url})
            if issues is not None:
                m_num = re.search(r"/(\d+)\s*$", url)
                issues.append(
                    {
                        "number": int(m_num.group(1)) if m_num else 0,
                        "title": issue_title,
                        "state": "OPEN",
                        "labels": [{"name": "paper"}, {"name": "dirk"}, {"name": "pending"}],
                        "body": body,
                        "url": url,
                    }
                )
        finally:
            Path(tf_path).unlink(missing_ok=True)
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

    return {
        "checked": dedup["checked"],
        "duplicates": dedup["duplicates"],
        "created": created,
        "skipped_non_oa": skipped_non_oa,
        "skipped_errors": skipped_errors,
    }


_ISSUE_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s<>\"')]+)", re.IGNORECASE)


def _extract_doi_from_issue(issue: dict[str, Any]) -> str | None:
    """Extract a DOI from a [DIRK] issue body if present."""
    body = issue.get("body") or ""
    m = _ISSUE_DOI_RE.search(body)
    if not m:
        return None
    return m.group(1).rstrip(".,;:")


def _fetch_dois_for_pmids(pmids: list[str]) -> dict[str, str]:
    """Batch-resolve DOIs for bare PMIDs via PubMed esummary."""
    import requests  # noqa: PLC0415

    out: dict[str, str] = {}
    for start in range(0, len(pmids), 200):
        batch = pmids[start : start + 200]
        try:
            resp = requests.post(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
                data={
                    "db": "pubmed",
                    "id": ",".join(batch),
                    "retmode": "json",
                    "email": "nf1-swarm@example.org",
                    "tool": "nf1-swarm",
                },
                timeout=20,
            )
            if resp.status_code != 200:
                continue
            result = resp.json().get("result") or {}
            for pid in batch:
                rec = result.get(pid)
                if not isinstance(rec, dict):
                    continue
                for aid in rec.get("articleids") or []:
                    if isinstance(aid, dict) and aid.get("idtype") == "doi" and aid.get("value"):
                        out[pid] = str(aid["value"]).strip()
                        break
        except Exception:
            continue
    return out


def _promote_title_to_oa(title: str) -> str:
    """Rewrite a [DIRK] issue title's trailing Paywalled/Publisher-OA tag (or lack of tag) to `— OA`."""
    cleaned = re.sub(
        r"\s*[—–-]\s*(?:PAYWALLED|PAYWALL|PUBLISHER-OA|PDF-BLOCKED)\s*$",
        "",
        title.strip(),
        flags=re.IGNORECASE,
    )
    if re.search(r"[—–-]\s*OA\s*$", cleaned, flags=re.IGNORECASE):
        return cleaned
    return f"{cleaned} — OA"


def rescue_paywalled_issues(
    repo_root: Path,
    issues: list[dict[str, Any]],
    *,
    limit: int = 100,
    apply: bool = False,
    pace_seconds: float = 1.5,
    unpaywall_lookup: Any = None,
    pdf_verifier: Any = None,
    doi_fetcher: Any = None,
    fetch: bool = True,
) -> dict[str, Any]:
    """Scan open non-OA [DIRK] issues, verify Unpaywall `%PDF-` availability, and optionally promote to OA."""
    sys.path.insert(0, str(repo_root))
    from literature.fetcher import lookup_unpaywall_pdf_url, verify_pdf_url  # noqa: PLC0415

    if unpaywall_lookup is None:
        unpaywall_lookup = lookup_unpaywall_pdf_url
    if pdf_verifier is None:
        pdf_verifier = verify_pdf_url
    if doi_fetcher is None:
        doi_fetcher = _fetch_dois_for_pmids

    claim_map, processed_set, _ = _collect_repo_pmid_state(repo_root, fetch=fetch)

    candidates: list[tuple[dict[str, Any], str, str | None]] = []
    for iss in sorted(issues, key=lambda x: int(x["number"])):
        if (iss.get("state") or "OPEN").upper() != "OPEN":
            continue
        title = iss.get("title") or ""
        if not title.upper().startswith("[DIRK]"):
            continue
        if _issue_is_oa_ready(iss):
            continue
        pmid = extract_pmid_from_issue(iss)
        if not pmid or pmid in claim_map or pmid in processed_set:
            continue
        doi = _extract_doi_from_issue(iss)
        candidates.append((iss, pmid, doi))
        if len(candidates) >= limit:
            break

    missing_doi_pmids = [pmid for _iss, pmid, doi in candidates if not doi]
    fetched_dois = doi_fetcher(missing_doi_pmids) if missing_doi_pmids else {}

    rescued: list[dict[str, Any]] = []
    skipped_no_doi = 0
    skipped_not_oa = 0
    skipped_non_pdf = 0

    for iss, pmid, doi in candidates:
        resolved_doi = doi or fetched_dois.get(pmid)
        if not resolved_doi:
            skipped_no_doi += 1
            continue
        pdf_url = unpaywall_lookup(resolved_doi)
        if not pdf_url:
            skipped_not_oa += 1
            continue
        if not pdf_verifier(pdf_url):
            skipped_non_pdf += 1
            continue

        num = int(iss["number"])
        new_title = _promote_title_to_oa(iss.get("title") or "")
        entry = {
            "issue_number": num,
            "pmid": pmid,
            "doi": resolved_doi,
            "unpaywall_pdf_url": pdf_url,
            "new_title": new_title,
            "applied": False,
        }
        if apply:
            subprocess.run(
                ["gh", "issue", "edit", str(num), "--title", new_title, "--add-label", "ready"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                check=True,
            )
            comment = (
                f"[Emily] STATUS: Verified Open Access PDF via Unpaywall (`%PDF-` confirmed).\n\n"
                f"Unpaywall PDF: {pdf_url}\n\n"
                f"Promoted issue to `OA` and added `ready` label for Dirk."
            )
            subprocess.run(
                ["gh", "issue", "comment", str(num), "--body", comment],
                cwd=repo_root,
                capture_output=True,
                text=True,
                check=True,
            )
            entry["applied"] = True
            if pace_seconds > 0:
                time.sleep(pace_seconds)
        rescued.append(entry)

    return {
        "scanned": len(candidates),
        "checked_with_doi": len(candidates) - skipped_no_doi,
        "rescued_count": len(rescued),
        "rescued": rescued,
        "skipped_no_doi": skipped_no_doi,
        "skipped_not_oa": skipped_not_oa,
        "skipped_non_pdf": skipped_non_pdf,
        "dry_run": not apply,
    }


def record_processed(
    processed_path: Path,
    paper: str,
    pmid: str,
    claim_count: int,
    claim_ids: list[str],
    processed_date: str | None = None,
) -> dict[str, Any]:
    """Idempotently append a paper entry to literature/processed.md."""
    pmid_clean = normalize_pmid(pmid)
    if pmid_clean in collect_markdown_pmids(processed_path):
        return {"updated": False, "reason": "already_present", "pmid": pmid_clean}

    d = processed_date or date.today().isoformat()
    ids_text = ", ".join(claim_ids) if claim_ids else "0 claims"
    row = f"| {paper} | {pmid_clean} | {claim_count} | {d} | {ids_text} |\n"
    existing = processed_path.read_text(encoding="utf-8") if processed_path.is_file() else (
        "# Processed Literature\n\n| Paper | PMID | Claims extracted | Date processed | Claim IDs |\n"
        "|-------|------|-----------------|----------------|-----------|\n"
    )
    if existing and not existing.endswith("\n"):
        existing += "\n"
    processed_path.write_text(existing + row, encoding="utf-8")
    return {"updated": True, "pmid": pmid_clean, "row": row.strip()}


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check,
    )


def push_worktree(
    worktree: Path,
    remote: str = "origin",
    target_branch: str = "main",
    max_retries: int = 5,
    remove: bool = False,
    record_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize fetch -> rebase origin/main -> push HEAD:main across concurrent worktrees.

    Never uses --force or --no-verify. Holds an flock on `<git-common-dir>/nf1-swarm-push.lock`
    so parallel agents never collide on origin/main. When `record_meta` is supplied, appends
    to `literature/processed.md` AFTER rebasing onto fresh origin/main inside the lock and
    amends the commit, preventing adjacent-line merge conflicts across parallel Dirk runs.
    """
    wt = worktree.resolve()
    common_dir = Path(_git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    main_checkout = common_dir.parent
    branch = _git(wt, "branch", "--show-current").stdout.strip()
    if not branch or branch == target_branch:
        raise RuntimeError(f"Refusing to run push-worktree on branch {branch!r} in {wt}")

    lock_path = common_dir / "nf1-swarm-push.lock"
    with lock_path.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        last_err = ""
        pushed_sha = ""
        for attempt in range(1, max_retries + 1):
            _git(wt, "fetch", remote, target_branch)
            rebase = _git(wt, "rebase", f"{remote}/{target_branch}", check=False)
            if rebase.returncode != 0:
                _git(wt, "rebase", "--abort", check=False)
                raise RuntimeError(f"Rebase conflict on {wt} (attempt {attempt}): {rebase.stderr.strip()}")
            if record_meta is not None:
                rec = record_processed(
                    processed_path=wt / "literature" / "processed.md",
                    paper=record_meta["paper"],
                    pmid=record_meta["pmid"],
                    claim_count=record_meta["claim_count"],
                    claim_ids=record_meta.get("claim_ids", []),
                    processed_date=record_meta.get("processed_date"),
                )
                if rec.get("updated"):
                    _git(wt, "add", "literature/processed.md")
                    _git(wt, "commit", "--amend", "--no-edit")
            push = _git(wt, "push", remote, f"HEAD:refs/heads/{target_branch}", check=False)
            if push.returncode == 0:
                pushed_sha = _git(wt, "rev-parse", "HEAD").stdout.strip()
                break
            last_err = (push.stderr or push.stdout).strip()
            # Hook refusal (e.g. PR-only path) must never be retried
            if "ERROR: this push would update main" in last_err or "pre-push" in last_err.lower():
                raise RuntimeError(f"Pre-push hook refused push from {wt}: {last_err}")
            time.sleep(min(2.0 * attempt, 5.0))
        else:
            raise RuntimeError(f"Failed to push {wt} after {max_retries} attempts: {last_err}")

        removed = False
        if remove:
            _git(wt, "fetch", remote, target_branch)
            _git(main_checkout, "worktree", "remove", str(wt))
            # Branches made by scripts/new_worktree.sh use --no-track, so `git branch -d` checks
            # shared-checkout HEAD (which may lag origin/main between cron syncs). Verify ancestry
            # against `<remote>/<target_branch>` before deleting.
            anc = _git(main_checkout, "merge-base", "--is-ancestor", branch, f"{remote}/{target_branch}", check=False)
            if anc.returncode != 0:
                raise RuntimeError(f"Refusing to delete {branch}: not an ancestor of {remote}/{target_branch}")
            _git(main_checkout, "branch", "-D", branch)
            removed = True

    return {
        "pushed_sha": pushed_sha,
        "branch": branch,
        "target_branch": target_branch,
        "removed": removed,
    }


def append_run_log(log_path: Path, record: dict[str, Any]) -> dict[str, Any]:
    """Append one compact JSON object line to the pipeline run log (JSONL)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    enriched = dict(record)
    enriched.setdefault("logged_at", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    line = json.dumps(enriched, sort_keys=True, separators=(",", ":")) + "\n"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line)
    return {"log_path": str(log_path), "run_id": enriched.get("run_id"), "bytes_written": len(line.encode("utf-8"))}


def log_run_and_push(
    repo_root: Path,
    record: dict[str, Any],
    log_rel_path: Path = DEFAULT_RUN_LOG_REL,
    remote: str = "origin",
    target_branch: str = "main",
) -> dict[str, Any]:
    """Append a run record to `logs/claim_pipeline_runs_log.jsonl` in an isolated Graude worktree and push."""
    run_id = str(record.get("run_id") or uuid.uuid4().hex[:8])
    suffix = f"runlog-{re.sub(r'[^a-zA-Z0-9_-]', '', run_id)[:16]}"
    branch = f"graude/pipeline-runlog-{suffix}"
    new_wt_script = repo_root / "scripts" / "new_worktree.sh"

    _git(repo_root, "fetch", remote, target_branch)
    res = subprocess.run(
        ["bash", str(new_wt_script), "graude", branch, suffix, "--base", f"{remote}/{target_branch}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    m = re.search(r"worktree:\s+(\S+)", res.stdout)
    if not m:
        raise RuntimeError(f"Could not parse worktree path from new_worktree.sh output: {res.stdout}")
    wt = Path(m.group(1))

    common_dir = Path(_git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    main_checkout = common_dir.parent
    lock_path = common_dir / "nf1-swarm-push.lock"

    with lock_path.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        _git(wt, "fetch", remote, target_branch)
        _git(wt, "reset", "--hard", f"{remote}/{target_branch}")
        log_file = wt / log_rel_path
        append_run_log(log_file, {**record, "run_id": run_id})
        _git(wt, "add", str(log_rel_path))
        papers_n = record.get("papers_attempted", 0)
        msg = (
            f"chore(graude): log claim pipeline run {run_id} ({papers_n} papers)\n\n"
            "Co-authored-by: Gregory Way <gregory.way@gmail.com>"
        )
        _git(wt, "commit", "-m", msg)
        _git(wt, "push", remote, f"HEAD:refs/heads/{target_branch}")
        pushed_sha = _git(wt, "rev-parse", "HEAD").stdout.strip()
        _git(wt, "fetch", remote, target_branch)
        _git(main_checkout, "worktree", "remove", str(wt))
        anc = _git(main_checkout, "merge-base", "--is-ancestor", branch, f"{remote}/{target_branch}", check=False)
        if anc.returncode == 0:
            _git(main_checkout, "branch", "-D", branch)

    return {
        "run_id": run_id,
        "log_path": str(log_rel_path),
        "pushed_sha": pushed_sha,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic queue, dedup, and serialized push CLI for the NF1 claim pipeline."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="Path to the nf1-swarm checkout (default: auto-detected from script path).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list-ready", help="List open [DIRK] issues not yet processed.")
    p_list.add_argument("--limit", type=int, default=20, help="Maximum issues to return (default: 20).")
    p_list.add_argument("--include-non-oa", action="store_true", help="Include paywalled / non-PMC issues.")
    p_list.add_argument("--primary-only", action="store_true", help="Exclude review/guideline issues.")
    p_list.add_argument("--issues", type=int, nargs="*", help="Restrict to specific GitHub issue numbers.")
    p_list.add_argument("--issues-json", type=Path, help="Read issues from JSON file instead of calling gh.")
    p_list.add_argument("--no-fetch", action="store_true", help="Skip best-effort git fetch origin main.")

    p_dedup = sub.add_parser("dedup-check", help="Check PMIDs against claims/, processed.md, queue.md, and GitHub issues.")
    p_dedup.add_argument("--pmids", nargs="+", required=True, help="PMIDs to check (with or without PMID: prefix).")
    p_dedup.add_argument("--offline", action="store_true", help="Skip gh issue list check.")
    p_dedup.add_argument("--issues-json", type=Path, help="Read issues from JSON file instead of calling gh.")
    p_dedup.add_argument("--no-fetch", action="store_true", help="Skip best-effort git fetch origin main.")

    p_queue = sub.add_parser("queue-cited", help="Verify and open deduped [DIRK] issues for newly cited primary PMIDs.")
    p_queue.add_argument("--pmids", nargs="+", required=True, help="Candidate cited primary PMIDs.")
    p_queue.add_argument("--source-issue", type=int, help="Originating issue number for provenance.")
    p_queue.add_argument("--max-new", type=int, default=25, help="Maximum new issues to open (default: 25).")
    p_queue.add_argument("--oa-only", action="store_true", help="Only open issues for PMC open-access papers.")
    p_queue.add_argument("--dry-run", action="store_true", help="Print planned issues without calling gh issue create.")
    p_queue.add_argument("--issues-json", type=Path, help="Read existing issues from JSON file instead of calling gh.")
    p_queue.add_argument("--no-fetch", action="store_true", help="Skip best-effort git fetch origin main.")

    p_rec = sub.add_parser("record-processed", help="Idempotently append a paper row to literature/processed.md.")
    p_rec.add_argument("--processed-file", type=Path, help="Path to processed.md (default: <repo-root>/literature/processed.md).")
    p_rec.add_argument("--paper", required=True, help="Short citation, e.g. 'Uusitalo 2017 (Br J Cancer)'.")
    p_rec.add_argument("--pmid", required=True, help="PubMed ID.")
    p_rec.add_argument("--claim-count", type=int, required=True, help="Number of extracted claims.")
    p_rec.add_argument("--claim-ids", nargs="*", default=[], help="Pending claim IDs extracted.")
    p_rec.add_argument("--date", dest="processed_date", help="ISO date YYYY-MM-DD (default: today).")

    p_push = sub.add_parser("push-worktree", help="Serialized fetch -> rebase origin/main -> push HEAD:main from a worktree.")
    p_push.add_argument("--worktree", type=Path, required=True, help="Path to agent worktree.")
    p_push.add_argument("--remote", default="origin", help="Git remote name (default: origin).")
    p_push.add_argument("--target-branch", default="main", help="Destination branch (default: main).")
    p_push.add_argument("--max-retries", type=int, default=5, help="Max rebase+push retries (default: 5).")
    p_push.add_argument("--remove", action="store_true", help="Remove worktree and delete local branch after push.")
    p_push.add_argument("--record-paper", help="Optional short citation to append to literature/processed.md after rebase inside the lock.")
    p_push.add_argument("--record-pmid", help="Optional PMID paired with --record-paper.")
    p_push.add_argument("--record-claim-count", type=int, default=0, help="Claim count paired with --record-paper.")
    p_push.add_argument("--record-claim-ids", nargs="*", default=[], help="Claim IDs paired with --record-paper.")
    p_push.add_argument("--record-date", help="ISO date YYYY-MM-DD paired with --record-paper (default: today).")

    p_log = sub.add_parser("log-run", help="Append a pipeline run record to logs/claim_pipeline_runs_log.jsonl.")
    p_log.add_argument("--record-file", type=Path, required=True, help="JSON file containing the run summary record.")
    p_log.add_argument("--log-file", type=Path, help="Local JSONL file path (used when --commit-push is not set).")
    p_log.add_argument("--commit-push", action="store_true", help="Append in an isolated Graude worktree and push to origin/main.")

    p_rescue = sub.add_parser("rescue-paywalled", help="Scan open non-OA [DIRK] issues and promote Unpaywall-verified PDF issues to OA.")
    p_rescue.add_argument("--limit", type=int, default=100, help="Max non-OA issues to scan (default: 100).")
    p_rescue.add_argument("--dry-run", action="store_true", help="Report rescuable issues without mutating GitHub (default).")
    p_rescue.add_argument("--apply", action="store_true", help="Rename matching issues to OA, add ready label, and comment.")
    p_rescue.add_argument("--pace-seconds", type=float, default=1.5, help="Pause between GitHub mutations under --apply (default: 1.5).")
    p_rescue.add_argument("--issues-json", type=Path, help="Optional offline JSON dump of gh issue list.")
    p_rescue.add_argument("--no-fetch", action="store_true", help="Skip git fetch origin main.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    ns = parser.parse_args(argv)
    repo_root: Path = ns.repo_root.resolve()

    if ns.command == "list-ready":
        issues = fetch_github_issues(
            repo_root,
            state="open",
            label="dirk",
            limit=DEFAULT_ISSUE_FETCH_LIMIT,
            issues_json=ns.issues_json,
        )
        result = list_ready_issues(
            repo_root=repo_root,
            issues=issues,
            limit=ns.limit,
            oa_only=not ns.include_non_oa,
            include_reviews=not ns.primary_only,
            only_issues=set(ns.issues) if ns.issues else None,
            fetch=not ns.no_fetch,
        )
        print(json.dumps(result, indent=2))
        return 0

    if ns.command == "dedup-check":
        issues = None if ns.offline else fetch_github_issues(
            repo_root, state="all", limit=DEFAULT_ISSUE_FETCH_LIMIT, issues_json=ns.issues_json
        )
        result = dedup_pmids(ns.pmids, repo_root=repo_root, issues=issues, fetch=not ns.no_fetch)
        print(json.dumps(result, indent=2))
        return 0

    if ns.command == "queue-cited":
        issues = fetch_github_issues(
            repo_root, state="all", limit=DEFAULT_ISSUE_FETCH_LIMIT, issues_json=ns.issues_json
        )
        result = queue_cited_pmids(
            pmids=ns.pmids,
            repo_root=repo_root,
            source_issue=ns.source_issue,
            max_new=ns.max_new,
            oa_only=ns.oa_only,
            dry_run=ns.dry_run,
            issues=issues,
            fetch=not ns.no_fetch,
        )
        if ns.issues_json and not ns.dry_run and result.get("created"):
            tmp_cache = ns.issues_json.with_suffix(ns.issues_json.suffix + ".tmp")
            tmp_cache.write_text(json.dumps(issues), encoding="utf-8")
            tmp_cache.replace(ns.issues_json)
        print(json.dumps(result, indent=2))
        return 0

    if ns.command == "record-processed":
        target = ns.processed_file or (repo_root / "literature" / "processed.md")
        result = record_processed(
            processed_path=target,
            paper=ns.paper,
            pmid=ns.pmid,
            claim_count=ns.claim_count,
            claim_ids=ns.claim_ids,
            processed_date=ns.processed_date,
        )
        print(json.dumps(result, indent=2))
        return 0

    if ns.command == "push-worktree":
        record_meta = None
        if ns.record_paper or ns.record_pmid:
            if not (ns.record_paper and ns.record_pmid):
                parser.error("--record-paper and --record-pmid must be provided together.")
            record_meta = {
                "paper": ns.record_paper,
                "pmid": ns.record_pmid,
                "claim_count": ns.record_claim_count,
                "claim_ids": ns.record_claim_ids,
                "processed_date": ns.record_date,
            }
        result = push_worktree(
            worktree=ns.worktree,
            remote=ns.remote,
            target_branch=ns.target_branch,
            max_retries=ns.max_retries,
            remove=ns.remove,
            record_meta=record_meta,
        )
        print(json.dumps(result, indent=2))
        return 0

    if ns.command == "log-run":
        record = json.loads(ns.record_file.read_text(encoding="utf-8"))
        if ns.commit_push:
            result = log_run_and_push(repo_root=repo_root, record=record)
        else:
            target = ns.log_file or (repo_root / DEFAULT_RUN_LOG_REL)
            result = append_run_log(target, record)
        print(json.dumps(result, indent=2))
        return 0

    if ns.command == "rescue-paywalled":
        issues = fetch_github_issues(
            repo_root, state="open", label="dirk", limit=DEFAULT_ISSUE_FETCH_LIMIT, issues_json=ns.issues_json
        )
        result = rescue_paywalled_issues(
            repo_root=repo_root,
            issues=issues,
            limit=ns.limit,
            apply=ns.apply and not ns.dry_run,
            pace_seconds=ns.pace_seconds,
            fetch=not ns.no_fetch,
        )
        print(json.dumps(result, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
