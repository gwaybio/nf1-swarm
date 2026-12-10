"""
Literature fetcher for Dirk.

Provides a consistent interface to fetch NF1 papers from:
  - PubMed/NCBI E-utilities (abstracts, metadata, PMC links)
  - PubMed Central (full text for open-access papers)
  - bioRxiv / arXiv (preprints, always free)

Usage:
    from literature.fetcher import PaperFetcher
    f = PaperFetcher(email="gregory.way@gmail.com")

    # Find papers
    pmids = f.search("NF1 neurofibromatosis MEK inhibitor", max_results=10)

    # Fetch a paper
    paper = f.fetch(pmid="32187458")
    print(paper.title, paper.abstract, paper.full_text)
"""
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import requests


ENTREZ_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
PMC_OA_BASE = "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/"
BIORXIV_API = "https://api.biorxiv.org/details"


@dataclass
class Paper:
    pmid: Optional[str] = None
    pmcid: Optional[str] = None
    doi: Optional[str] = None
    title: str = ""
    abstract: str = ""
    authors: list[str] = field(default_factory=list)
    journal: str = ""
    year: Optional[int] = None
    pubdate: Optional[str] = None  # ISO date YYYY-MM-DD from PubMed efetch
    full_text: Optional[str] = None
    full_text_source: Optional[str] = None  # "pmc", "biorxiv", "arxiv", "unavailable"

    @property
    def has_full_text(self) -> bool:
        return self.full_text is not None

    @property
    def best_identifier(self) -> str:
        return self.doi or self.pmid or self.pmcid or "unknown"


class PaperFetcher:
    """Fetch papers from open academic sources."""

    def __init__(self, email: str = "gregory.way@gmail.com", rate_limit: float = 0.4):
        """
        Args:
            email: Required by NCBI for E-utilities (identifies your app).
            rate_limit: Seconds between requests (NCBI allows 3/sec without key).
        """
        self.email = email
        self.rate_limit = rate_limit
        self._last_request = 0.0

    def _get(self, url: str, params: dict = None, timeout: int = 30) -> requests.Response:
        """Rate-limited GET."""
        elapsed = time.time() - self._last_request
        if elapsed < self.rate_limit:
            time.sleep(self.rate_limit - elapsed)
        resp = requests.get(url, params=params, timeout=timeout)
        self._last_request = time.time()
        resp.raise_for_status()
        return resp

    # ── Search ────────────────────────────────────────────────────────────────

    def search(self, query: str, max_results: int = 20, db: str = "pubmed") -> list[str]:
        """Search PubMed and return a list of PMIDs."""
        params = {
            "db": db,
            "term": query,
            "retmax": max_results,
            "retmode": "json",
            "email": self.email,
            "tool": "nf1-swarm",
        }
        resp = self._get(f"{ENTREZ_BASE}/esearch.fcgi", params=params)
        return resp.json().get("esearchresult", {}).get("idlist", [])

    # ── Fetch by PMID ─────────────────────────────────────────────────────────

    def fetch(self, pmid: str) -> Paper:
        """Fetch a paper by PMID. Attempts full text if available via PMC."""
        paper = self._fetch_summary(pmid)
        if paper.pmcid:
            full_text = self._fetch_pmc_fulltext(paper.pmcid)
            if full_text:
                paper.full_text = full_text
                paper.full_text_source = "pmc"
        if not paper.full_text:
            paper.full_text_source = "unavailable"
        return paper

    def fetch_by_doi(self, doi: str) -> Paper:
        """Fetch a paper by DOI via PubMed ID lookup."""
        pmids = self.search(f"{doi}[doi]", max_results=1)
        if not pmids:
            # Try as preprint
            if "biorxiv" in doi or "10.1101" in doi:
                return self._fetch_biorxiv(doi)
            return Paper(doi=doi, full_text_source="unavailable")
        return self.fetch(pmids[0])

    def _fetch_summary(self, pmid: str) -> Paper:
        """Fetch title, abstract, authors, year, PMCID from NCBI."""
        pmid_clean = _clean_pmid(pmid)
        params = {
            "db": "pubmed",
            "id": pmid_clean,
            "retmode": "xml",
            "email": self.email,
            "tool": "nf1-swarm",
        }
        resp = self._get(f"{ENTREZ_BASE}/efetch.fcgi", params=params)
        return _parse_pubmed_xml(resp.text, pmid_clean)

    # ── PMC full text ─────────────────────────────────────────────────────────

    def _fetch_pmc_fulltext(self, pmcid: str) -> Optional[str]:
        """Fetch full text from PubMed Central (E-utilities with OAI-PMH fallback).

        Returns None if full text XML is unavailable.
        """
        pmcid_clean = pmcid.strip().upper().removeprefix("PMC")
        if not pmcid_clean:
            return None

        # Primary: NCBI E-utilities efetch (db=pmc)
        efetch_params = {
            "db": "pmc",
            "id": f"PMC{pmcid_clean}",
            "retmode": "xml",
            "email": self.email,
            "tool": "nf1-swarm",
        }
        try:
            resp = self._get(f"{ENTREZ_BASE}/efetch.fcgi", params=efetch_params, timeout=45)
            text = _extract_text_from_pmc_xml(resp.text)
            if text:
                return text
        except Exception:
            pass

        # Fallback: PMC OAI-PMH (returns namespace-qualified JATS XML)
        oai_params = {
            "verb": "GetRecord",
            "identifier": f"oai:pubmedcentral.nih.gov:{pmcid_clean}",
            "metadataPrefix": "pmc",
        }
        try:
            resp = self._get(PMC_OA_BASE, params=oai_params, timeout=45)
            return _extract_text_from_pmc_xml(resp.text)
        except Exception:
            return None

    def check_pmc_availability(self, pmid: str) -> Optional[str]:
        """Return PMCID if paper is in PMC, else None."""
        pmid_clean = _clean_pmid(pmid)
        params = {
            "db": "pubmed",
            "id": pmid_clean,
            "retmode": "json",
            "email": self.email,
            "tool": "nf1-swarm",
        }
        resp = self._get(f"{ENTREZ_BASE}/esummary.fcgi", params=params)
        data = resp.json().get("result", {}).get(pmid_clean, {})
        return _extract_pmcid_from_esummary(data)

    # ── bioRxiv ───────────────────────────────────────────────────────────────

    def _fetch_biorxiv(self, doi: str) -> Paper:
        """Fetch preprint from bioRxiv API."""
        clean_doi = doi.replace("https://doi.org/", "").replace("http://doi.org/", "")
        try:
            resp = self._get(f"{BIORXIV_API}/biorxiv/{clean_doi}")
            collection = resp.json().get("collection", [])
            if not collection:
                return Paper(doi=doi, full_text_source="unavailable")
            item = collection[-1]  # Latest version
            return Paper(
                doi=doi,
                title=item.get("title", ""),
                abstract=item.get("abstract", ""),
                authors=[item.get("authors", "")],
                journal="bioRxiv",
                year=int(item.get("date", "2000")[:4]),
                full_text=item.get("abstract"),  # bioRxiv API only returns abstract
                full_text_source="biorxiv",
            )
        except Exception:
            return Paper(doi=doi, full_text_source="unavailable")


# ── XML & JSON parsers ────────────────────────────────────────────────────────

def _clean_pmid(pmid: str) -> str:
    """Normalize a PMID string (accepts '36684394' or 'PMID:36684394')."""
    cleaned = str(pmid).strip()
    if cleaned.upper().startswith("PMID:"):
        cleaned = cleaned[5:].strip()
    return cleaned


def _extract_pmcid_from_esummary(data: dict) -> Optional[str]:
    """Extract PMCID from an NCBI PubMed esummary article record."""
    if not isinstance(data, dict):
        return None
    articleids = data.get("articleids")
    if isinstance(articleids, list):
        for entry in articleids:
            if not isinstance(entry, dict):
                continue
            if entry.get("idtype") == "pmc":
                val = (entry.get("value") or "").strip()
                if val:
                    return val if val.upper().startswith("PMC") else f"PMC{val}"
        for entry in articleids:
            if not isinstance(entry, dict):
                continue
            if entry.get("idtype") == "pmcid":
                val = (entry.get("value") or "").strip()
                match = re.search(r"PMC\d+", val, flags=re.IGNORECASE)
                if match:
                    return match.group(0).upper()
    pmcid = data.get("pmcid")
    if isinstance(pmcid, str) and pmcid.strip():
        val = pmcid.strip()
        return val if val.upper().startswith("PMC") else f"PMC{val}"
    return None


def _local_name(tag: object) -> str:
    """Return XML local tag name with any Clark-notation namespace stripped."""
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _collect_pmc_blocks(elem: ET.Element) -> list[str]:
    """Collect leaf-level text blocks from a PMC JATS element without duplicating nested sections."""
    blocks: list[str] = []
    for child in elem:
        name = _local_name(child.tag)
        if name in {"title", "p"}:
            text = "".join(child.itertext()).strip()
            if text:
                blocks.append(text)
        elif name == "tr":
            cells = [
                "".join(cell.itertext()).strip()
                for cell in child
                if _local_name(cell.tag) in {"th", "td"}
            ]
            row = " | ".join(c for c in cells if c)
            if row:
                blocks.append(row)
        else:
            blocks.extend(_collect_pmc_blocks(child))
    return blocks


def _parse_pubmed_xml(xml: str, pmid: str) -> Paper:
    """Parse PubMed efetch XML into a Paper."""
    pmid_clean = _clean_pmid(pmid)
    try:
        root = ET.fromstring(xml)
        article = root.find(".//PubmedArticle")
        if article is None:
            return Paper(pmid=pmid_clean)

        medline_article = article.find("./MedlineCitation/Article")
        scope = medline_article if medline_article is not None else article

        title_el = scope.find("./ArticleTitle") if medline_article is not None else scope.find(".//ArticleTitle")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""

        abstract_els = (
            scope.findall("./Abstract/AbstractText")
            if medline_article is not None
            else scope.findall(".//AbstractText")
        )
        abstract_parts = ["".join(t.itertext()).strip() for t in abstract_els]
        abstract = " ".join(p for p in abstract_parts if p)

        authors = []
        author_els = (
            scope.findall("./AuthorList/Author")
            if medline_article is not None
            else scope.findall(".//Author")
        )
        for a in author_els:
            last = (a.findtext("LastName") or "").strip()
            fore = (a.findtext("ForeName") or "").strip()
            if last:
                authors.append(f"{last} {fore}".strip())

        pubdate_el = (
            scope.find("./Journal/JournalIssue/PubDate")
            if medline_article is not None
            else scope.find(".//PubDate")
        )
        year_text = (pubdate_el.findtext("Year") or "").strip() if pubdate_el is not None else ""
        year = int(year_text) if year_text.isdigit() else None

        # Build ISO pubdate from Year/Month/Day when available
        month_text = (pubdate_el.findtext("Month") or "").strip() if pubdate_el is not None else ""
        day_text = (pubdate_el.findtext("Day") or "").strip() if pubdate_el is not None else ""
        pubdate: Optional[str] = None
        if year_text.isdigit() and month_text:
            try:
                # Month may be numeric ("8") or abbreviated name ("Aug")
                month_fmt = "%m" if month_text.isdigit() else "%b"
                if day_text.isdigit():
                    parsed = datetime.strptime(
                        f"{year_text}-{month_text}-{day_text}", f"%Y-{month_fmt}-%d"
                    )
                else:
                    parsed = datetime.strptime(
                        f"{year_text}-{month_text}", f"%Y-{month_fmt}"
                    )
                pubdate = parsed.date().isoformat()
            except (ValueError, TypeError):
                pubdate = None

        journal_path = "./Journal/Title" if medline_article is not None else ".//Journal/Title"
        journal = (scope.findtext(journal_path) or "").strip()

        # Scope strictly to the paper's own PubmedData/ArticleIdList so cited
        # references in PubmedData/ReferenceList never overwrite pmcid or doi.
        pmcid = None
        doi = None
        for id_el in article.findall("./PubmedData/ArticleIdList/ArticleId"):
            id_type = id_el.get("IdType")
            val = (id_el.text or "").strip()
            if not val:
                continue
            if id_type == "pmc" and pmcid is None:
                pmcid = val
            elif id_type == "doi" and doi is None:
                doi = val

        # Fallback to ELocationID[@EIdType='doi'] when PubmedData lacks a DOI
        if doi is None and medline_article is not None:
            for eloc in medline_article.findall("./ELocationID"):
                if eloc.get("EIdType") == "doi":
                    val = (eloc.text or "").strip()
                    if val:
                        doi = val
                        break

        return Paper(
            pmid=pmid_clean,
            pmcid=pmcid,
            doi=doi,
            title=title,
            abstract=abstract,
            authors=authors,
            journal=journal,
            year=year,
            pubdate=pubdate,
        )
    except Exception:
        return Paper(pmid=pmid_clean)


def _extract_text_from_pmc_xml(xml: str) -> Optional[str]:
    """Extract readable full text from PMC XML (E-utilities or OAI-PMH JATS).

    Returns None if the XML has no full-text <body> (e.g., OAI-PMH error or
    publisher-restricted article where only front matter/abstract is returned).
    """
    try:
        root = ET.fromstring(xml)
        article = next(
            (el for el in root.iter() if _local_name(el.tag) == "article"),
            root,
        )

        # Require an actual <body> element so abstract-only / restricted XML is not
        # misreported as full text.
        body = next((c for c in article if _local_name(c.tag) == "body"), None)
        if body is None:
            body = next((el for el in article.iter() if _local_name(el.tag) == "body"), None)
        if body is None:
            return None

        body_blocks = _collect_pmc_blocks(body)
        if not body_blocks:
            fallback = "".join(body.itertext()).strip()
            if fallback:
                body_blocks = [fallback]

        body_text = "\n\n".join(body_blocks)
        if len(body_text) <= 200:
            return None

        parts: list[str] = []
        front = next((c for c in article if _local_name(c.tag) == "front"), None)
        if front is not None:
            for abs_el in (el for el in front.iter() if _local_name(el.tag) == "abstract"):
                abs_blocks = _collect_pmc_blocks(abs_el)
                if not abs_blocks:
                    fallback = "".join(abs_el.itertext()).strip()
                    if fallback:
                        abs_blocks = [fallback]
                parts.extend(abs_blocks)

        parts.extend(body_blocks)
        return "\n\n".join(parts)
    except Exception:
        return None
