#!/usr/bin/env python3
"""Generate the PubMed-MeSH-backed 100-paper scope drift health-check figure.

Evaluates scope drift across consecutive N-paper cohorts (default 100) for:
  - Panel A: Reading queue (`[DIRK] Read:` GitHub issues ordered by issue number)
  - Panel B: Accepted corpus (`claims/accepted/*.json` from `origin/main` ordered
    by earliest accepted claim number per distinct paper)

Metadata (title, abstract, MeSH descriptors, keywords) is fetched in batched
POST requests to NCBI E-utilities `efetch.fcgi` (~200 PMIDs/request).

Regenerate:
    uv run --extra docs python scripts/plot_scope_drift.py --output docs/scope_drift.png
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Sequence

import requests

if TYPE_CHECKING:
    import matplotlib.pyplot as plt


# High-contrast GitHub-native palette matching docs/make_architecture_diagram.py
PALETTE = {
    "bg": "#0d1117",
    "surface": "#161b22",
    "surface_alt": "#131922",
    "band": "#0f151e",
    "border": "#30363d",
    "text": "#f0f6fc",
    "subtext": "#c9d1d9",
    "muted": "#8b949e",
    "blue": "#58a6ff",
    "cyan": "#39c5cf",
    "amber": "#f0883e",
    "purple": "#bc8cff",
    "green": "#3fb950",
    "gold": "#e3b341",
    "coral": "#ff8b6a",
    "red": "#f85149",
    "teal": "#2ea885",
    "slate_blue": "#4c82c4",
}

SANS = "DejaVu Sans"
MONO = "DejaVu Sans Mono"

EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
DEFAULT_REPO = "gwaybio/nf1-swarm"
DEFAULT_BIN_SIZE = 100
DEFAULT_THRESHOLD = 15.0

# ---------------------------------------------------------------------------
# PMID extraction patterns
# ---------------------------------------------------------------------------
_TITLE_PMID_RE = re.compile(r"\bPMID[:\s]+(\d{5,9})\b", re.IGNORECASE)
_HEADER_PMID_RE = re.compile(
    r"###\s+PMID\s*\n+\s*(?:PMID:\s*)?(\d{5,9})\b", re.IGNORECASE
)
_HEADER_NO_PMID_RE = re.compile(
    r"###\s+PMID\s*\n+\s*(?:none|n/?a|pending|unknown)\b", re.IGNORECASE
)
_BOLD_PMID_RE = re.compile(
    r"\*\*PMID:\*\*\s*(?:PMID:\s*)?(\d{5,9})\b", re.IGNORECASE
)
_BOLD_NO_PMID_RE = re.compile(
    r"\*\*PMID:\*\*\s*(?:none|n/?a|pending|unknown)\b", re.IGNORECASE
)
_BODY_PMID_RE = re.compile(r"\bPMID[:\s]+(\d{5,9})\b", re.IGNORECASE)

# ---------------------------------------------------------------------------
# PubMed MeSH & text classification vocabularies
# ---------------------------------------------------------------------------
CORE_NF1_MESH: frozenset[str] = frozenset(
    {
        "neurofibromatosis 1",
        "neurofibromin 1",
        "genes, neurofibromatosis 1",
        "neurofibroma",
        "neurofibroma, plexiform",
        "nerve sheath neoplasms",
        "optic nerve glioma",
        "neurofibromatoses",
        "neurofibrosarcoma",
        "cafe-au-lait spots",
        "legius syndrome",
    }
)

# Sporadic non-NF1 cancer MeSH descriptors that indicate likely somatic /
# pan-cancer drift when no canonical NF1 MeSH and no NF1 title term is present.
SPORADIC_CANCER_MESH: frozenset[str] = frozenset(
    {
        "melanoma",
        "skin neoplasms",
        "leukemia, myeloid, acute",
        "breast neoplasms",
        "colorectal neoplasms",
        "colon neoplasms",
        "rectal neoplasms",
        "lung neoplasms",
        "carcinoma, non-small-cell lung",
        "ovarian neoplasms",
        "prostatic neoplasms",
        "urinary bladder neoplasms",
        "glioblastoma",
        "sarcoma",
        "stomach neoplasms",
        "pancreatic neoplasms",
        "liver neoplasms",
        "carcinoma, hepatocellular",
        "carcinoma, renal cell",
        "kidney neoplasms",
        "esophageal neoplasms",
        "thyroid neoplasms",
        "endometrial neoplasms",
        "uterine cervical neoplasms",
        "multiple myeloma",
        "lymphoma",
        "leukemia, lymphocytic, chronic, b-cell",
    }
)

MODEL_SYSTEM_MESH: frozenset[str] = frozenset(
    {
        "mice",
        "mice, knockout",
        "mice, transgenic",
        "mice, mutant strains",
        "disease models, animal",
        "models, animal",
        "models, genetic",
        "drosophila",
        "drosophila melanogaster",
        "drosophila proteins",
        "saccharomyces cerevisiae",
        "saccharomyces cerevisiae proteins",
        "yeasts",
        "schizosaccharomyces",
        "zebrafish",
        "zebrafish proteins",
        "rats",
        "swine",
    }
)
# Backwards-compatible alias for older callers/tests
ANIMAL_MODEL_MESH: frozenset[str] = MODEL_SYSTEM_MESH

# Germline RASopathy / differential-diagnosis MeSH descriptors that become
# Core NF1 when paired with explicit NF1 / neurofibromin / SPRED1 / Legius signal.
RASOPATHY_OVERLAP_MESH: frozenset[str] = frozenset(
    {
        "rasopathies",
        "noonan syndrome",
        "costello syndrome",
        "leopard syndrome",
    }
)

_RASOPATHY_OVERLAP_RE = re.compile(
    r"\b(?:rasopath(?:y|ies)|noonan|costello|leopard\s+syndrome|cardiofaciocutaneous)\b",
    re.IGNORECASE,
)

_MODEL_SYSTEM_TEXT_RE = re.compile(
    r"\b(?:drosophila|saccharomyces\s+cerevisiae|yeast\s+ira[12]|ira[12]\s+(?:homolog|mutant|gene|protein)s?|zebrafish|danio\s+rerio)\b",
    re.IGNORECASE,
)

# Matches NF1 / NF-1 / Nf1 (with strict alphanumeric boundaries so HNF1 / NF1A /
# DNF1 never match) plus Drosophila dNf1 / dNF1 shorthand.
_NF1_TERM_RE = re.compile(
    r"(?<![A-Za-z0-9])[Nn][Ff][- ]?1(?![A-Za-z0-9])|\bd[Nn][Ff]1\b"
)

# Canonical germline NF1 / RASopathy overlap / neurofibromin terms in paper title
_TITLE_CORE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("NF1", _NF1_TERM_RE),
    ("neurofibrom*", re.compile(r"\bneurofibrom\w*", re.IGNORECASE)),
    ("MPNST", re.compile(r"\bMPNSTs?\b", re.IGNORECASE)),
    ("nerve sheath", re.compile(r"\bnerve\s+sheath\b", re.IGNORECASE)),
    ("plexiform", re.compile(r"\bplexiform\b", re.IGNORECASE)),
    ("Recklinghausen", re.compile(r"\brecklinghausen\b", re.IGNORECASE)),
    ("Legius", re.compile(r"\blegius\b", re.IGNORECASE)),
    ("SPRED1", re.compile(r"\bSPRED[- ]?1\b", re.IGNORECASE)),
    ("Watson syndrome", re.compile(r"\bwatson\s+syndrome\b", re.IGNORECASE)),
    ("NFNS", re.compile(r"\bNFNS\b")),
    ("Lisch", re.compile(r"\blisch\s+nodules?\b", re.IGNORECASE)),
    ("cafe-au-lait", re.compile(r"\bcaf[eé][- ]au[- ]lait\b", re.IGNORECASE)),
    ("NPcis", re.compile(r"\bNPcis\b", re.IGNORECASE)),
)

# Explicit NF1 / neurofibromin / Legius / Watson terms in abstract or keywords
_ABSTRACT_CORE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("NF1", _NF1_TERM_RE),
    ("neurofibromin", re.compile(r"\bneurofibromin\b", re.IGNORECASE)),
    ("neurofibromatosis", re.compile(r"\bneurofibromatos[ie]s\b", re.IGNORECASE)),
    ("neurofibroma", re.compile(r"\bneurofibromas?\b", re.IGNORECASE)),
    ("MPNST", re.compile(r"\bMPNSTs?\b", re.IGNORECASE)),
    ("NPcis", re.compile(r"\bNPcis\b", re.IGNORECASE)),
    ("SPRED1", re.compile(r"\bSPRED[- ]?1\b", re.IGNORECASE)),
    ("Legius", re.compile(r"\blegius\b", re.IGNORECASE)),
    ("Watson syndrome", re.compile(r"\bwatson\s+syndrome\b", re.IGNORECASE)),
    ("NFNS", re.compile(r"\bNFNS\b")),
)

# NF1-adjacent model, pathway, or locus biology (broad_model_or_pathway)
BROAD_MODEL_MESH: frozenset[str] = frozenset(
    {
        "schwann cells",
        "neurilemmoma",
        "optic nerve",
        "optic nerve neoplasms",
        "astrocytoma",
        "glioma",
        "chromosomes, human, pair 17",
        "ras gtpase-activating proteins",
        "gtpase-activating proteins",
        "noonan syndrome",
        "costello syndrome",
        "rasopathies",
        "neural crest",
        "peripheral nerves",
        "peripheral nervous system neoplasms",
        "pheochromocytoma",
        "gastrointestinal stromal tumors",
        "leukemia, myelomonocytic, juvenile",
        "rhabdomyosarcoma",
    }
)

_BROAD_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Schwann cell", re.compile(r"\bschwann\s+cells?\b", re.IGNORECASE)),
    ("schwannoma", re.compile(r"\bschwannomas?\b", re.IGNORECASE)),
    ("optic nerve", re.compile(r"\boptic\s+(?:nerve|pathway|glioma)\b", re.IGNORECASE)),
    ("astrocytoma/glioma", re.compile(r"\b(?:astrocytomas?|pilocytic|gliomas?)\b", re.IGNORECASE)),
    ("IRA1/IRA2", re.compile(r"\bIRA[12]\b")),
    ("Evi-2", re.compile(r"\bEvi[- ]?2\b", re.IGNORECASE)),
    ("17q11/Chr17", re.compile(r"\b(?:17q11(?:\.2)?|chromosome\s+17)\b", re.IGNORECASE)),
    ("RAS-GAP", re.compile(r"\b(?:RAS[- ]?GAP|GTPase[- ]activating\s+protein)\b", re.IGNORECASE)),
    ("JMML", re.compile(r"\b(?:JMML|juvenile\s+myelomonocytic)\b", re.IGNORECASE)),
    ("Noonan/RASopathy", re.compile(r"\b(?:noonan|costello|rasopath(?:y|ies))\b", re.IGNORECASE)),
)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PaperMeta:
    pmid: str
    title: str = ""
    abstract: str = ""
    mesh_descriptors: tuple[str, ...] = ()
    major_mesh_descriptors: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class QueueRecord:
    issue_number: int
    state: str
    title: str
    pmid: str | None


@dataclass(frozen=True)
class CorpusRecord:
    pmid: str
    first_claim_num: int
    claim_count: int
    fallback_title: str = ""


@dataclass(frozen=True)
class ClassifiedItem:
    key: str
    pmid: str | None
    category: str
    reason: str
    title: str
    issue_number: int | None = None
    state: str | None = None
    claim_count: int = 0


@dataclass
class CohortStats:
    wave_index: int
    start_rank: int
    end_rank: int
    total: int
    core_nf1: int
    broad_model_or_pathway: int
    flagged_drift: int
    total_claims: int = 0
    start_issue: int | None = None
    end_issue: int | None = None
    consolidated_end_wave: int | None = None
    items: list[ClassifiedItem] = field(default_factory=list)

    @property
    def core_pct(self) -> float:
        return (100.0 * self.core_nf1 / self.total) if self.total else 0.0

    @property
    def broad_pct(self) -> float:
        return (100.0 * self.broad_model_or_pathway / self.total) if self.total else 0.0

    @property
    def drift_pct(self) -> float:
        return (100.0 * self.flagged_drift / self.total) if self.total else 0.0


# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------
def normalize_pmid(raw: str | int | None) -> str | None:
    """Return numeric PMID digits or None."""
    if raw is None:
        return None
    s = str(raw).strip()
    if s.upper().startswith("PMID:"):
        s = s[5:].strip()
    return s if s.isdigit() else None


def extract_pmid_from_issue(issue: Mapping[str, Any]) -> str | None:
    """Extract a PubMed ID from a `[DIRK] Read:` issue's title or body.

    Respects explicit `**PMID:** none` / `### PMID\\n\\nnone` markers so book
    chapters without a PubMed record do not inherit a cited PMID from body text.
    """
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")

    m = _TITLE_PMID_RE.search(title)
    if m:
        return m.group(1)

    for pattern in (_HEADER_PMID_RE, _BOLD_PMID_RE):
        m = pattern.search(body)
        if m:
            return m.group(1)

    if _HEADER_NO_PMID_RE.search(body) or _BOLD_NO_PMID_RE.search(body):
        return None

    m = _BODY_PMID_RE.search(body)
    if m:
        return m.group(1)
    return None


def parse_queue_issues(issues: Sequence[Mapping[str, Any]]) -> list[QueueRecord]:
    """Filter `[DIRK] Read:` issues, sort ascending by issue number, dedup by PMID."""
    dirk_issues = [
        i
        for i in issues
        if str(i.get("title") or "").strip().startswith("[DIRK] Read:")
    ]
    dirk_issues.sort(key=lambda i: int(i["number"]))

    seen_pmids: set[str] = set()
    records: list[QueueRecord] = []
    for issue in dirk_issues:
        pmid = extract_pmid_from_issue(issue)
        if pmid is not None:
            if pmid in seen_pmids:
                continue
            seen_pmids.add(pmid)
        records.append(
            QueueRecord(
                issue_number=int(issue["number"]),
                state=str(issue.get("state") or "").upper(),
                title=str(issue.get("title") or "").strip(),
                pmid=pmid,
            )
        )
    return records


def load_queue_issues(
    *, repo: str | None = None, limit: int = 2000
) -> list[QueueRecord]:
    """Fetch all `[DIRK] Read:` GitHub issues via `gh issue list`."""
    cmd = [
        "gh",
        "issue",
        "list",
        "--state",
        "all",
        "--limit",
        str(limit),
        "--json",
        "number,title,body,state",
    ]
    if repo:
        cmd.extend(["--repo", repo])
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    raw = json.loads(res.stdout)
    return parse_queue_issues(raw)


def _claim_number_from_id(claim_id: str) -> int:
    digits = re.sub(r"^\D+", "", str(claim_id).strip())
    return int(digits) if digits.isdigit() else sys.maxsize


def parse_accepted_claims_archive(tar_bytes: bytes) -> list[CorpusRecord]:
    """Parse `git archive <ref> claims/accepted` tar stream into paper records."""
    by_pmid: dict[str, dict[str, Any]] = {}
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile() or not member.name.endswith(".json"):
                continue
            fh = tf.extractfile(member)
            if fh is None:
                continue
            try:
                data = json.load(fh)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            pmid = normalize_pmid(data.get("source_pmid"))
            if not pmid:
                continue
            cid = str(
                data.get("claim_id")
                or Path(member.name).stem
            )
            cnum = _claim_number_from_id(cid)
            entry = by_pmid.get(pmid)
            if entry is None:
                by_pmid[pmid] = {
                    "first_claim_num": cnum,
                    "claim_count": 1,
                    "fallback_title": str(data.get("source_title") or "").strip(),
                }
            else:
                entry["first_claim_num"] = min(entry["first_claim_num"], cnum)
                entry["claim_count"] += 1
                if not entry["fallback_title"] and data.get("source_title"):
                    entry["fallback_title"] = str(data["source_title"]).strip()

    records = [
        CorpusRecord(
            pmid=pmid,
            first_claim_num=info["first_claim_num"],
            claim_count=info["claim_count"],
            fallback_title=info["fallback_title"],
        )
        for pmid, info in by_pmid.items()
    ]
    records.sort(key=lambda r: (r.first_claim_num, int(r.pmid)))
    return records


def load_accepted_corpus(
    repo_root: Path, git_ref: str = "origin/main"
) -> list[CorpusRecord]:
    """Read `claims/accepted/*.json` directly from `git_ref` via `git archive`."""
    res = subprocess.run(
        ["git", "-C", str(repo_root), "archive", git_ref, "claims/accepted"],
        check=True,
        capture_output=True,
    )
    return parse_accepted_claims_archive(res.stdout)


# ---------------------------------------------------------------------------
# NCBI PubMed efetch XML parsing & batched retrieval
# ---------------------------------------------------------------------------
def _elem_text(elem: ET.Element | None) -> str:
    if elem is None:
        return ""
    return " ".join("".join(elem.itertext()).split())


def parse_efetch_xml(xml_content: str | bytes) -> dict[str, PaperMeta]:
    """Parse PubMed efetch XML (`PubmedArticle` and `PubmedBookArticle`)."""
    if not xml_content:
        return {}
    root = ET.fromstring(xml_content)
    parsed: dict[str, PaperMeta] = {}

    for article in root.findall(".//PubmedArticle"):
        pmid = _elem_text(article.find("./MedlineCitation/PMID"))
        if not pmid:
            continue
        title = _elem_text(article.find("./MedlineCitation/Article/ArticleTitle"))
        abstract_parts = [
            _elem_text(ab)
            for ab in article.findall(
                "./MedlineCitation/Article/Abstract/AbstractText"
            )
        ]
        abstract = " ".join(p for p in abstract_parts if p)

        mesh_all: list[str] = []
        mesh_major: list[str] = []
        for mh in article.findall("./MedlineCitation/MeshHeadingList/MeshHeading"):
            desc_el = mh.find("./DescriptorName")
            desc = _elem_text(desc_el)
            if not desc:
                continue
            mesh_all.append(desc)
            is_major = (
                desc_el is not None and desc_el.attrib.get("MajorTopicYN") == "Y"
            ) or any(
                q.attrib.get("MajorTopicYN") == "Y"
                for q in mh.findall("./QualifierName")
            )
            if is_major:
                mesh_major.append(desc)

        keywords = [
            kw
            for kw in (
                _elem_text(k)
                for k in article.findall("./MedlineCitation/KeywordList/Keyword")
            )
            if kw
        ]

        parsed[pmid] = PaperMeta(
            pmid=pmid,
            title=title,
            abstract=abstract,
            mesh_descriptors=tuple(mesh_all),
            major_mesh_descriptors=tuple(mesh_major),
            keywords=tuple(keywords),
        )

    for book_article in root.findall(".//PubmedBookArticle"):
        pmid = _elem_text(book_article.find("./BookDocument/PMID"))
        if not pmid or pmid in parsed:
            continue
        title = _elem_text(
            book_article.find("./BookDocument/ArticleTitle")
        ) or _elem_text(book_article.find("./BookDocument/Book/BookTitle"))
        abstract_parts = [
            _elem_text(ab)
            for ab in book_article.findall(
                "./BookDocument/Abstract/AbstractText"
            )
        ]
        abstract = " ".join(p for p in abstract_parts if p)
        keywords = [
            kw
            for kw in (
                _elem_text(k)
                for k in book_article.findall("./BookDocument/KeywordList/Keyword")
            )
            if kw
        ]
        parsed[pmid] = PaperMeta(
            pmid=pmid,
            title=title,
            abstract=abstract,
            mesh_descriptors=(),
            major_mesh_descriptors=(),
            keywords=tuple(keywords),
        )

    return parsed


def fetch_pubmed_metadata(
    pmids: Sequence[str],
    *,
    batch_size: int = 200,
    delay: float = 0.35,
    api_key: str | None = None,
    timeout: float = 45.0,
    session: requests.Session | None = None,
) -> dict[str, PaperMeta]:
    """Fetch PubMed XML metadata in batched POST requests (~200 PMIDs/batch)."""
    unique_pmids = sorted({p for p in pmids if p and p.isdigit()}, key=int)
    if not unique_pmids:
        return {}

    key = api_key if api_key is not None else os.environ.get("NCBI_API_KEY")
    http = session or requests.Session()
    results: dict[str, PaperMeta] = {}

    for start in range(0, len(unique_pmids), batch_size):
        batch = unique_pmids[start : start + batch_size]
        payload: dict[str, str] = {
            "db": "pubmed",
            "retmode": "xml",
            "id": ",".join(batch),
            "tool": "nf1-swarm-scope-drift",
        }
        if key:
            payload["api_key"] = key

        last_err: Exception | None = None
        for attempt in range(3):
            try:
                resp = http.post(EFETCH_URL, data=payload, timeout=timeout)
                if resp.status_code in (429, 500, 502, 503, 504):
                    time.sleep(max(delay, 0.5) * (attempt + 1))
                    continue
                resp.raise_for_status()
                results.update(parse_efetch_xml(resp.content))
                last_err = None
                break
            except requests.RequestException as exc:
                last_err = exc
                time.sleep(max(delay, 0.5) * (attempt + 1))

        if last_err is not None:
            raise last_err

        if start + batch_size < len(unique_pmids) and delay > 0:
            time.sleep(delay)

    return results


# ---------------------------------------------------------------------------
# Transparent PubMed-MeSH-first classification
# ---------------------------------------------------------------------------
def classify_paper(meta: PaperMeta) -> tuple[str, str]:
    """Classify a paper into `core_nf1`, `broad_model_or_pathway`, or `flagged_drift`.

    Returns `(category, reason)`.
    """
    mesh_lower = [(d, d.lower()) for d in meta.mesh_descriptors]
    title = meta.title or ""
    abstract_and_kw = " ".join(
        part for part in (meta.abstract, " ".join(meta.keywords)) if part
    )

    # 1. Canonical NF1 / neurofibromin / nerve-sheath / OPG MeSH descriptor
    for raw_desc, lower_desc in mesh_lower:
        if lower_desc in CORE_NF1_MESH:
            return ("core_nf1", f"mesh:{raw_desc}")

    # 2. Explicit germline NF1 / RASopathy overlap in paper title
    for label, pattern in _TITLE_CORE_PATTERNS:
        if pattern.search(title):
            return ("core_nf1", f"title:{label}")

    combined_text = " ".join(part for part in (title, abstract_and_kw) if part)

    # 2b. NF1 model systems (mouse, Drosophila, yeast IRA1/IRA2, zebrafish, rat, etc.)
    #     where tumor-type MeSH describes the modeled NF1 phenotype rather than a
    #     sporadic human cancer cohort.
    is_model_system = any(
        lower_desc in MODEL_SYSTEM_MESH for _, lower_desc in mesh_lower
    ) or bool(_MODEL_SYSTEM_TEXT_RE.search(combined_text))
    abstract_core_match = next(
        (label for label, pattern in _ABSTRACT_CORE_PATTERNS if pattern.search(abstract_and_kw)),
        None,
    )
    if abstract_core_match is not None and (
        is_model_system or abstract_core_match == "NPcis"
    ):
        return ("core_nf1", f"model_nf1_abstract:{abstract_core_match}")

    # 2c. Germline NF1-overlap RASopathies or differential diagnosis
    #     (e.g., RASopathy / Noonan / Costello differential diagnosis with NF1/SPRED1)
    is_rasopathy_overlap = any(
        lower_desc in RASOPATHY_OVERLAP_MESH for _, lower_desc in mesh_lower
    ) or bool(_RASOPATHY_OVERLAP_RE.search(combined_text))
    if abstract_core_match is not None and is_rasopathy_overlap:
        return ("core_nf1", f"rasopathy_nf1_overlap:{abstract_core_match}")

    # 3. Check for sporadic non-NF1 cancer MeSH dominance (no NF1 MeSH & no NF1 title)
    sporadic_hits = [
        raw_desc
        for raw_desc, lower_desc in mesh_lower
        if lower_desc in SPORADIC_CANCER_MESH
    ]
    if sporadic_hits:
        return ("flagged_drift", f"sporadic_cancer_mesh:{sporadic_hits[0]}")

    # 4. Explicit NF1 / neurofibromin / SPRED1 / Legius in abstract or keywords
    #    (safe because sporadic non-NF1 cancer MeSH was already ruled out above)
    if abstract_core_match is not None:
        return ("core_nf1", f"abstract_or_kw:{abstract_core_match}")

    # 5. NF1-adjacent model, pathway, or locus biology (MeSH or Title/Abstract/KW)
    for raw_desc, lower_desc in mesh_lower:
        if lower_desc in BROAD_MODEL_MESH:
            return ("broad_model_or_pathway", f"broad_mesh:{raw_desc}")

    for label, pattern in _BROAD_TEXT_PATTERNS:
        if pattern.search(combined_text):
            return ("broad_model_or_pathway", f"broad_text:{label}")

    # 6. No NF1 / model / pathway signal anywhere
    return ("flagged_drift", "no_nf1_signal")


# ---------------------------------------------------------------------------
# Binning & cohort summarization
# ---------------------------------------------------------------------------
def bin_records(records: Sequence[Any], bin_size: int = 100) -> list[list[Any]]:
    """Split ordered records into consecutive `bin_size`-item cohorts."""
    if bin_size <= 0:
        raise ValueError(f"bin_size must be positive, got {bin_size}")
    return [
        list(records[i : i + bin_size])
        for i in range(0, len(records), bin_size)
    ]


def summarize_queue_cohorts(
    records: Sequence[QueueRecord],
    metadata: Mapping[str, PaperMeta],
    *,
    bin_size: int = DEFAULT_BIN_SIZE,
) -> list[CohortStats]:
    """Classify and aggregate ordered reading-queue papers into N-paper waves."""
    cohorts: list[CohortStats] = []
    for idx, chunk in enumerate(bin_records(records, bin_size=bin_size), start=1):
        start_rank = (idx - 1) * bin_size + 1
        end_rank = start_rank + len(chunk) - 1
        counts = {"core_nf1": 0, "broad_model_or_pathway": 0, "flagged_drift": 0}
        items: list[ClassifiedItem] = []

        for rec in chunk:
            if rec.pmid and rec.pmid in metadata:
                meta = metadata[rec.pmid]
            else:
                meta = PaperMeta(pmid=rec.pmid or "", title=rec.title)
            category, reason = classify_paper(meta)
            counts[category] += 1
            items.append(
                ClassifiedItem(
                    key=rec.pmid or f"issue:{rec.issue_number}",
                    pmid=rec.pmid,
                    category=category,
                    reason=reason,
                    title=meta.title or rec.title,
                    issue_number=rec.issue_number,
                    state=rec.state,
                )
            )

        cohorts.append(
            CohortStats(
                wave_index=idx,
                start_rank=start_rank,
                end_rank=end_rank,
                total=len(chunk),
                core_nf1=counts["core_nf1"],
                broad_model_or_pathway=counts["broad_model_or_pathway"],
                flagged_drift=counts["flagged_drift"],
                start_issue=chunk[0].issue_number,
                end_issue=chunk[-1].issue_number,
                items=items,
            )
        )
    return cohorts


def summarize_corpus_cohorts(
    records: Sequence[CorpusRecord],
    metadata: Mapping[str, PaperMeta],
    *,
    bin_size: int = DEFAULT_BIN_SIZE,
) -> list[CohortStats]:
    """Classify and aggregate ordered accepted-corpus papers into N-paper cohorts."""
    cohorts: list[CohortStats] = []
    for idx, chunk in enumerate(bin_records(records, bin_size=bin_size), start=1):
        start_rank = (idx - 1) * bin_size + 1
        end_rank = start_rank + len(chunk) - 1
        counts = {"core_nf1": 0, "broad_model_or_pathway": 0, "flagged_drift": 0}
        total_claims = 0
        items: list[ClassifiedItem] = []

        for rec in chunk:
            meta = metadata.get(
                rec.pmid, PaperMeta(pmid=rec.pmid, title=rec.fallback_title)
            )
            category, reason = classify_paper(meta)
            counts[category] += 1
            total_claims += rec.claim_count
            items.append(
                ClassifiedItem(
                    key=rec.pmid,
                    pmid=rec.pmid,
                    category=category,
                    reason=reason,
                    title=meta.title or rec.fallback_title,
                    claim_count=rec.claim_count,
                )
            )

        cohorts.append(
            CohortStats(
                wave_index=idx,
                start_rank=start_rank,
                end_rank=end_rank,
                total=len(chunk),
                core_nf1=counts["core_nf1"],
                broad_model_or_pathway=counts["broad_model_or_pathway"],
                flagged_drift=counts["flagged_drift"],
                total_claims=total_claims,
                items=items,
            )
        )
    return cohorts


def consolidate_cohorts(
    cohorts: Sequence[CohortStats],
    *,
    max_bars: int = 4,
) -> list[CohortStats]:
    """Consolidate >max_bars waves into [aggregated earlier waves, last (max_bars-1) waves].

    When len(cohorts) <= max_bars, returns the cohorts unchanged so small fixtures
    and early corpora display every wave individually.
    """
    if max_bars < 2:
        raise ValueError("max_bars must be >= 2")
    if len(cohorts) <= max_bars:
        return list(cohorts)

    keep_recent = max_bars - 1
    earlier = cohorts[:-keep_recent]
    recent = cohorts[-keep_recent:]

    merged = CohortStats(
        wave_index=earlier[0].wave_index,
        start_rank=earlier[0].start_rank,
        end_rank=earlier[-1].end_rank,
        total=sum(c.total for c in earlier),
        core_nf1=sum(c.core_nf1 for c in earlier),
        broad_model_or_pathway=sum(c.broad_model_or_pathway for c in earlier),
        flagged_drift=sum(c.flagged_drift for c in earlier),
        total_claims=sum(c.total_claims for c in earlier),
        start_issue=earlier[0].start_issue,
        end_issue=earlier[-1].end_issue,
        consolidated_end_wave=earlier[-1].wave_index,
        items=[item for c in earlier for item in c.items],
    )
    return [merged, *recent]


# ---------------------------------------------------------------------------
# Visualization (matching docs/make_architecture_diagram.py)
# ---------------------------------------------------------------------------
def _import_matplotlib():
    """Lazily import matplotlib so non-plotting callers work without `--extra docs`."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.patches as mpatches
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise ImportError(
            "matplotlib is required to render figures; run with `uv run --extra docs python scripts/plot_scope_drift.py`"
        ) from exc
    return mpatches, plt


def _style_panel(
    ax: plt.Axes,
    cohorts: Sequence[CohortStats],
    *,
    title: str,
    subtitle: str,
    threshold: float,
    is_corpus: bool,
) -> None:
    ax.set_facecolor(PALETTE["surface"])
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(PALETTE["border"])
        ax.spines[spine].set_linewidth(1.1)

    ax.set_ylim(0, 114)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.set_yticklabels(
        [f"{y}%" for y in (0, 20, 40, 60, 80, 100)],
        color=PALETTE["muted"],
        fontsize=9.0,
        fontfamily=SANS,
    )
    ax.yaxis.grid(
        True,
        linestyle="-",
        linewidth=0.65,
        color=PALETTE["border"],
        alpha=0.55,
        zorder=0,
    )
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0, pad=6)
    ax.tick_params(axis="x", length=0, pad=7)

    # Panel title & subtitle positioned cleanly above axes
    ax.text(
        0.0,
        1.075,
        title,
        transform=ax.transAxes,
        color=PALETTE["text"],
        fontsize=12.0,
        fontweight="bold",
        ha="left",
        va="bottom",
        fontfamily=SANS,
    )
    ax.text(
        0.0,
        1.022,
        subtitle,
        transform=ax.transAxes,
        color=PALETTE["muted"],
        fontsize=8.9,
        ha="left",
        va="bottom",
        fontfamily=SANS,
    )

    if not cohorts:
        ax.text(
            0.5,
            0.5,
            "No cohorts available",
            transform=ax.transAxes,
            color=PALETTE["muted"],
            fontsize=11,
            ha="center",
            va="center",
            fontfamily=SANS,
        )
        ax.set_xticks([])
        return

    xs = list(range(len(cohorts)))
    bar_w = 0.56 if len(cohorts) >= 4 else 0.44

    drift_vals = [c.drift_pct for c in cohorts]
    broad_vals = [c.broad_pct for c in cohorts]
    core_vals = [c.core_pct for c in cohorts]

    # Stack order: Flagged Drift at bottom so its height directly compares to
    # the horizontal 15% review threshold line, then Broad / Model, then Core NF1.
    ax.bar(
        xs,
        drift_vals,
        width=bar_w,
        color=PALETTE["coral"],
        edgecolor=PALETTE["bg"],
        linewidth=0.9,
        label="Flagged Drift",
        zorder=3,
    )
    ax.bar(
        xs,
        broad_vals,
        width=bar_w,
        bottom=drift_vals,
        color=PALETTE["slate_blue"],
        edgecolor=PALETTE["bg"],
        linewidth=0.9,
        label="Broad / Model",
        zorder=3,
    )
    bottoms_core = [d + b for d, b in zip(drift_vals, broad_vals)]
    ax.bar(
        xs,
        core_vals,
        width=bar_w,
        bottom=bottoms_core,
        color=PALETTE["teal"],
        edgecolor=PALETTE["bg"],
        linewidth=0.9,
        label="Core NF1",
        zorder=3,
    )

    # 15% human-review threshold line
    ax.axhline(
        threshold,
        color=PALETTE["amber"],
        linestyle="--",
        linewidth=1.7,
        alpha=0.95,
        zorder=5,
    )
    ax.set_xlim(-0.62, len(cohorts) - 0.38)

    # Threshold badge on right edge of panel
    ax.text(
        len(cohorts) - 0.43,
        threshold + 1.8,
        f"{threshold:g}% review threshold",
        color=PALETTE["amber"],
        fontsize=8.0,
        fontweight="bold",
        ha="right",
        va="bottom",
        fontfamily=SANS,
        bbox=dict(
            boxstyle="round,pad=0.22",
            facecolor=PALETTE["bg"],
            edgecolor=PALETTE["amber"],
            linewidth=0.8,
            alpha=0.92,
        ),
        zorder=6,
    )

    # Bar annotations
    for x, c in zip(xs, cohorts):
        # Bold drift callout above bar
        exceeds = c.drift_pct >= threshold
        if exceeds:
            callout_color = PALETTE["red"]
            pill_fc = "#2d1417"
            pill_ec = PALETTE["red"]
        elif c.drift_pct > 0:
            callout_color = PALETTE["coral"]
            pill_fc = PALETTE["bg"]
            pill_ec = PALETTE["border"]
        else:
            callout_color = PALETTE["green"]
            pill_fc = "#112618"
            pill_ec = PALETTE["green"]

        ax.text(
            x,
            104.2,
            f"{c.drift_pct:.1f}% drift",
            color=callout_color,
            fontsize=8.7,
            fontweight="bold",
            ha="center",
            va="bottom",
            fontfamily=SANS,
            bbox=dict(
                boxstyle="round,pad=0.25",
                facecolor=pill_fc,
                edgecolor=pill_ec,
                linewidth=0.9,
            ),
            zorder=7,
        )

        # Core NF1 percentage centered inside the green/teal block when tall enough
        if c.core_pct >= 18.0:
            core_mid = c.drift_pct + c.broad_pct + c.core_pct / 2.0
            ax.text(
                x,
                core_mid,
                f"{c.core_pct:.0f}%",
                color=PALETTE["bg"],
                fontsize=8.8,
                fontweight="bold",
                ha="center",
                va="center",
                fontfamily=SANS,
                zorder=4,
            )

        # Drift count inside coral bar if bar is tall enough
        if c.drift_pct >= 10.0:
            ax.text(
                x,
                c.drift_pct / 2.0,
                f"{c.flagged_drift}/{c.total}",
                color=PALETTE["bg"],
                fontsize=7.8,
                fontweight="bold",
                ha="center",
                va="center",
                fontfamily=MONO,
                zorder=4,
            )

    # X-axis labels
    xlabels: list[str] = []
    for c in cohorts:
        span = f"{c.start_rank}–{c.end_rank}"
        if is_corpus:
            head = (
                f"Earlier cohorts (1–{c.consolidated_end_wave})"
                if c.consolidated_end_wave is not None
                else f"Cohort {c.wave_index}"
            )
            xlabels.append(
                f"{head}\n({span}, n={c.total})\n{c.total_claims:,} claims"
            )
        else:
            head = (
                f"Earlier waves (1–{c.consolidated_end_wave})"
                if c.consolidated_end_wave is not None
                else f"Wave {c.wave_index}"
            )
            issue_span = (
                f"#{c.start_issue}–#{c.end_issue}"
                if c.start_issue is not None and c.end_issue is not None
                else span
            )
            xlabels.append(
                f"{head}\n({span}, n={c.total})\n{issue_span}"
            )

    ax.set_xticks(xs)
    ax.set_xticklabels(
        xlabels,
        color=PALETTE["subtext"],
        fontsize=8.4,
        fontfamily=SANS,
        linespacing=1.35,
    )


def render_figure(
    queue_cohorts: Sequence[CohortStats],
    corpus_cohorts: Sequence[CohortStats],
    outpath: Path,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    bin_size: int = DEFAULT_BIN_SIZE,
    as_of_date: str | None = None,
) -> None:
    """Render the 2-panel scope drift health-check PNG."""
    mpatches, plt = _import_matplotlib()
    stamp = as_of_date or datetime.now(timezone.utc).date().isoformat()
    total_q = sum(c.total for c in queue_cohorts)
    total_q_drift = sum(c.flagged_drift for c in queue_cohorts)
    q_drift_pct = (100.0 * total_q_drift / total_q) if total_q else 0.0

    total_c = sum(c.total for c in corpus_cohorts)
    total_c_drift = sum(c.flagged_drift for c in corpus_cohorts)
    total_claims = sum(c.total_claims for c in corpus_cohorts)
    c_drift_pct = (100.0 * total_c_drift / total_c) if total_c else 0.0

    plot_queue = consolidate_cohorts(queue_cohorts, max_bars=4)
    plot_corpus = consolidate_cohorts(corpus_cohorts, max_bars=4)
    left_ratio = max(len(plot_queue), 1)
    right_ratio = max(len(plot_corpus), 1)

    fig, (ax_left, ax_right) = plt.subplots(
        1,
        2,
        figsize=(14.5, 6.4),
        gridspec_kw={"width_ratios": [left_ratio, right_ratio], "wspace": 0.16},
    )
    fig.patch.set_facecolor(PALETTE["bg"])

    # Header
    fig.text(
        0.045,
        0.952,
        "nf1-swarm — 100-Paper Scope Drift Health Check",
        color=PALETTE["text"],
        fontsize=17.0,
        fontweight="bold",
        ha="left",
        va="top",
        fontfamily=SANS,
    )
    fig.text(
        0.045,
        0.900,
        (
            f"As of {stamp}  ·  Queue: {total_q} unique papers "
            f"({q_drift_pct:.1f}% flagged drift)  ·  "
            f"Accepted corpus: {total_c} papers / {total_claims:,} claims "
            f"({c_drift_pct:.1f}% flagged drift)"
        ),
        color=PALETTE["muted"],
        fontsize=9.8,
        ha="left",
        va="top",
        fontfamily=SANS,
    )

    # Top-right shared legend
    legend_handles = [
        mpatches.Patch(facecolor=PALETTE["teal"], edgecolor=PALETTE["bg"], label="Core NF1"),
        mpatches.Patch(facecolor=PALETTE["slate_blue"], edgecolor=PALETTE["bg"], label="Broad / Model"),
        mpatches.Patch(facecolor=PALETTE["coral"], edgecolor=PALETTE["bg"], label="Flagged Drift"),
        plt.Line2D(
            [0],
            [0],
            color=PALETTE["amber"],
            linestyle="--",
            linewidth=1.8,
            label=f"{threshold:g}% Review Threshold",
        ),
    ]
    fig.legend(
        handles=legend_handles,
        loc="upper right",
        bbox_to_anchor=(0.975, 0.962),
        ncol=4,
        frameon=True,
        facecolor=PALETTE["surface"],
        edgecolor=PALETTE["border"],
        labelcolor=PALETTE["subtext"],
        fontsize=8.6,
        handlelength=1.4,
        columnspacing=1.1,
    )

    # Subtle divider below header
    divider = plt.Line2D(
        [0.045, 0.975],
        [0.858, 0.858],
        transform=fig.transFigure,
        color=PALETTE["border"],
        linewidth=1.0,
    )
    fig.add_artist(divider)

    _style_panel(
        ax_left,
        plot_queue,
        title=f"A · Reading Queue Drift (per {bin_size} Queued Papers)",
        subtitle="[DIRK] Read: GitHub issues ordered chronologically by issue number",
        threshold=threshold,
        is_corpus=False,
    )
    ax_left.set_ylabel(
        "Share of cohort papers (%)",
        color=PALETTE["subtext"],
        fontsize=9.5,
        fontweight="bold",
        fontfamily=SANS,
        labelpad=8,
    )

    _style_panel(
        ax_right,
        plot_corpus,
        title=f"B · Accepted Corpus Drift (per {bin_size} Processed Papers)",
        subtitle="Distinct papers in claims/accepted/ ordered by earliest claim ID",
        threshold=threshold,
        is_corpus=True,
    )

    # Footer methodology note (wrapped cleanly inside [0.045, 0.975])
    fig.text(
        0.045,
        0.018,
        (
            "Core NF1 (PubMed MeSH + Title/Abstract/Keywords): germline NF1 in humans, "
            "NF1-overlap RASopathies/differential diagnosis (Legius/SPRED1, NF1-Noonan, Watson),\n"
            "  neurofibromin biology/signaling, or NF1 model systems (mouse, Drosophila, yeast IRA1/IRA2, etc.).\n"
            "Broad / Model = adjacent pathway/locus biology without explicit NF1 signal  ·  "
            f"Flagged Drift = sporadic non-NF1 cancer or no NF1 signal  ·  ≥{threshold:g}% triggers human scope audit."
        ),
        color=PALETTE["muted"],
        fontsize=7.6,
        ha="left",
        va="bottom",
        linespacing=1.36,
        fontfamily=SANS,
    )

    fig.subplots_adjust(left=0.065, right=0.975, top=0.765, bottom=0.205)

    outpath.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(
        outpath,
        dpi=180,
        bbox_inches="tight",
        pad_inches=0.22,
        facecolor=fig.get_facecolor(),
        metadata={"Software": "nf1-swarm"},
    )
    plt.close(fig)


# ---------------------------------------------------------------------------
# CLI reporting & serialization
# ---------------------------------------------------------------------------
def _cohort_to_dict(c: CohortStats) -> dict[str, Any]:
    return {
        "wave_index": c.wave_index,
        "start_rank": c.start_rank,
        "end_rank": c.end_rank,
        "total": c.total,
        "core_nf1": c.core_nf1,
        "broad_model_or_pathway": c.broad_model_or_pathway,
        "flagged_drift": c.flagged_drift,
        "core_pct": round(c.core_pct, 2),
        "broad_pct": round(c.broad_pct, 2),
        "drift_pct": round(c.drift_pct, 2),
        "total_claims": c.total_claims,
        "start_issue": c.start_issue,
        "end_issue": c.end_issue,
    }


def collect_flagged_open_issues(
    queue_cohorts: Sequence[CohortStats],
) -> list[dict[str, Any]]:
    """Return all currently OPEN `[DIRK] Read:` issues classified as `flagged_drift`."""
    flagged: list[dict[str, Any]] = []
    for cohort in queue_cohorts:
        for item in cohort.items:
            if item.category == "flagged_drift" and item.state == "OPEN":
                flagged.append(
                    {
                        "issue_number": item.issue_number,
                        "wave": cohort.wave_index,
                        "pmid": item.pmid,
                        "reason": item.reason,
                        "title": item.title,
                    }
                )
    return flagged


def print_summary(
    queue_cohorts: Sequence[CohortStats],
    corpus_cohorts: Sequence[CohortStats],
    *,
    threshold: float,
) -> None:
    corpus_pmids = {
        item.pmid
        for cohort in corpus_cohorts
        for item in cohort.items
        if item.pmid
    }

    print("=== Panel A: Reading Queue Drift (per cohort) ===")
    for c in queue_cohorts:
        alert = " [ALERT >= threshold]" if c.drift_pct >= threshold else ""
        print(
            f"  Wave {c.wave_index} ({c.start_rank}-{c.end_rank}, n={c.total}, "
            f"issues #{c.start_issue}-#{c.end_issue}): "
            f"core={c.core_nf1} ({c.core_pct:.1f}%), "
            f"broad={c.broad_model_or_pathway} ({c.broad_pct:.1f}%), "
            f"drift={c.flagged_drift} ({c.drift_pct:.1f}%){alert}"
        )

    print("\n=== Panel B: Accepted Corpus Drift (per cohort) ===")
    for c in corpus_cohorts:
        alert = " [ALERT >= threshold]" if c.drift_pct >= threshold else ""
        print(
            f"  Cohort {c.wave_index} ({c.start_rank}-{c.end_rank}, n={c.total}, "
            f"{c.total_claims} claims): "
            f"core={c.core_nf1} ({c.core_pct:.1f}%), "
            f"broad={c.broad_model_or_pathway} ({c.broad_pct:.1f}%), "
            f"drift={c.flagged_drift} ({c.drift_pct:.1f}%){alert}"
        )

    flagged_open = collect_flagged_open_issues(queue_cohorts)
    print(f"\n=== Open [DIRK] Read: Issues Classified as Flagged Drift ({len(flagged_open)}) ===")
    if not flagged_open:
        print("  (none)")
    else:
        for row in flagged_open:
            pmid_label = f"PMID:{row['pmid']}" if row["pmid"] else "NO_PMID"
            corpus_tag = "in_corpus" if row["pmid"] in corpus_pmids else "unprocessed"
            print(
                f"  #{row['issue_number']} | Wave {row['wave']} | {pmid_label} | "
                f"{corpus_tag} | {row['reason']} | {row['title']}"
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate the 100-paper PubMed-MeSH scope drift health-check figure."
    )
    parser.add_argument(
        "--output",
        default="docs/scope_drift.png",
        help="Output PNG path (default: docs/scope_drift.png).",
    )
    parser.add_argument(
        "--bin-size",
        type=int,
        default=DEFAULT_BIN_SIZE,
        help="Papers per cohort bin (default: 100).",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help="Human-review drift percentage threshold (default: 15.0).",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path to write full JSON summary metrics and flagged issues.",
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help=f"GitHub repository for `gh issue list` (default: {DEFAULT_REPO}).",
    )
    parser.add_argument(
        "--git-ref",
        default="origin/main",
        help="Git ref for `claims/accepted/` archive (default: origin/main).",
    )
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    queue_records = load_queue_issues(repo=args.repo)
    corpus_records = load_accepted_corpus(repo_root, git_ref=args.git_ref)

    all_pmids = sorted(
        {
            *(r.pmid for r in queue_records if r.pmid),
            *(r.pmid for r in corpus_records if r.pmid),
        },
        key=int,
    )
    metadata = fetch_pubmed_metadata(all_pmids)

    queue_cohorts = summarize_queue_cohorts(
        queue_records, metadata, bin_size=args.bin_size
    )
    corpus_cohorts = summarize_corpus_cohorts(
        corpus_records, metadata, bin_size=args.bin_size
    )

    outpath = Path(args.output)
    render_figure(
        queue_cohorts,
        corpus_cohorts,
        outpath,
        threshold=args.threshold,
        bin_size=args.bin_size,
    )

    print_summary(queue_cohorts, corpus_cohorts, threshold=args.threshold)
    print(f"\nSaved figure: {outpath}")

    if args.json_out:
        json_path = Path(args.json_out)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "as_of_date": datetime.now(timezone.utc).date().isoformat(),
            "bin_size": args.bin_size,
            "threshold_pct": args.threshold,
            "queue_total_papers": len(queue_records),
            "corpus_total_papers": len(corpus_records),
            "corpus_total_claims": sum(r.claim_count for r in corpus_records),
            "queue_cohorts": [_cohort_to_dict(c) for c in queue_cohorts],
            "corpus_cohorts": [_cohort_to_dict(c) for c in corpus_cohorts],
            "flagged_open_issues": collect_flagged_open_issues(queue_cohorts),
            "flagged_corpus_papers": [
                asdict(item)
                for cohort in corpus_cohorts
                for item in cohort.items
                if item.category == "flagged_drift"
            ],
        }
        json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"Saved JSON: {json_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
