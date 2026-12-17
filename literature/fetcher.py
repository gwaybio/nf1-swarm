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
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests


ENTREZ_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
PMC_OA_BASE = "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/"
EUROPE_PMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EUROPE_PMC_FULLTEXT_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
UNPAYWALL_API_BASE = "https://api.unpaywall.org/v2/{doi}"
UNPAYWALL_DEFAULT_EMAIL = "nf1-swarm@example.org"
BIORXIV_API = "https://api.biorxiv.org/details"
PAYWALLED_PDF_DIR = Path(__file__).resolve().parent / "paywalled_pdfs"
PDF_USER_AGENT = "nf1-swarm/0.1 (mailto:nf1-swarm@example.org)"


def lookup_unpaywall_pdf_url(
    doi: str,
    *,
    email: str = UNPAYWALL_DEFAULT_EMAIL,
    timeout: float = 8.0,
) -> Optional[str]:
    """Query Unpaywall v2 by DOI and return a candidate OA PDF URL, or None if unavailable."""
    clean_doi = str(doi or "").strip().removeprefix("DOI:").removeprefix("doi:").strip()
    clean_doi = clean_doi.replace("https://doi.org/", "").replace("http://doi.org/", "").strip()
    if not clean_doi or clean_doi.lower() == "none":
        return None
    try:
        resp = requests.get(
            UNPAYWALL_API_BASE.format(doi=clean_doi),
            params={"email": email},
            headers={"User-Agent": PDF_USER_AGENT},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, dict) or not data.get("is_oa"):
            return None
        best = data.get("best_oa_location")
        if isinstance(best, dict) and best.get("url_for_pdf"):
            return str(best["url_for_pdf"]).strip()
        for loc in data.get("oa_locations") or []:
            if isinstance(loc, dict) and loc.get("url_for_pdf"):
                return str(loc["url_for_pdf"]).strip()
        return None
    except Exception:
        return None


def verify_pdf_url(
    url: str,
    *,
    timeout: float = 10.0,
    user_agent: str = PDF_USER_AGENT,
) -> bool:
    """Return True iff `url` directly serves genuine `%PDF-` bytes (rejects 403/HTML/challenges cleanly)."""
    if not url or not str(url).strip().lower().startswith(("http://", "https://")):
        return False
    try:
        resp = requests.get(
            url,
            headers={"Range": "bytes=0-15", "User-Agent": user_agent},
            timeout=timeout,
            allow_redirects=True,
            stream=True,
        )
        try:
            if resp.status_code not in (200, 206):
                return False
            buf = b""
            for chunk in resp.iter_content(chunk_size=64):
                if chunk:
                    buf += chunk
                    if len(buf) >= 5:
                        break
            return buf.startswith(b"%PDF-")
        finally:
            resp.close()
    except Exception:
        return False


def _extract_pdf_text(pdf_path: Path) -> Optional[str]:
    """Extract clean text from a verified local PDF via literature/text_cleaner.py (graceful if marker-pdf absent)."""
    try:
        with open(pdf_path, "rb") as fh:
            if not fh.read(5).startswith(b"%PDF-"):
                return None
    except OSError:
        return None
    try:
        from literature.text_cleaner import convert_pdf  # noqa: PLC0415

        rendered = convert_pdf(pdf_path, disable_ocr=True)
        text = (rendered.get("body") or rendered.get("full") or "").strip()
        return text or None
    except (ImportError, SystemExit, Exception):
        return None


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
    full_text_source: Optional[str] = None  # "local_pdf", "pmc", "europe_pmc_xml", "unpaywall_pdf", "biorxiv", "unavailable"
    access_source: Optional[str] = None     # "local_pdf", "pmc_xml", "europe_pmc_xml", "unpaywall_pdf", "biorxiv", "unavailable"

    @property
    def has_full_text(self) -> bool:
        return self.full_text is not None

    @property
    def best_identifier(self) -> str:
        return self.doi or self.pmid or self.pmcid or "unknown"


class PaperFetcher:
    """Fetch papers from open academic sources."""

    def __init__(
        self,
        email: str = "gregory.way@gmail.com",
        rate_limit: float = 0.4,
        local_pdf_dir: Path | None = None,
        unpaywall_email: str = UNPAYWALL_DEFAULT_EMAIL,
    ):
        """
        Args:
            email: Required by NCBI for E-utilities (identifies your app).
            rate_limit: Seconds between requests (NCBI allows 3/sec without key).
            local_pdf_dir: Directory checked first for local PMID<id>.pdf files.
            unpaywall_email: Polite email parameter for Unpaywall API lookups.
        """
        self.email = email
        self.rate_limit = rate_limit
        self.local_pdf_dir = Path(local_pdf_dir) if local_pdf_dir is not None else PAYWALLED_PDF_DIR
        self.unpaywall_email = unpaywall_email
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
        """Fetch a paper by PMID using an ordered full-text fallback chain.

        Fallback order:
          1. Local PDF (literature/paywalled_pdfs/PMID<id>.pdf)
          2. PMC OA XML (NCBI E-utilities / OAI-PMH)
          3. Europe PMC fullTextXML (with 2-attempt retry on transient HTTP 503)
          4. Unpaywall best_oa_location.url_for_pdf (strict %PDF- magic-byte check)
        """
        pmid_clean = _clean_pmid(pmid)
        paper = self._fetch_summary(pmid_clean)

        # 1. Local PDF
        local_text = self._fetch_local_pdf(pmid_clean)
        if local_text:
            paper.full_text = local_text
            paper.full_text_source = "local_pdf"
            paper.access_source = "local_pdf"
            return paper

        # 2. PMC OA XML
        if paper.pmcid:
            pmc_text = self._fetch_pmc_fulltext(paper.pmcid)
            if pmc_text:
                paper.full_text = pmc_text
                paper.full_text_source = "pmc"
                paper.access_source = "pmc_xml"
                return paper

        # 3. Europe PMC fullTextXML (2-attempt retry on transient 503)
        epmc_text = self._fetch_europe_pmc_fulltext(pmid_clean, paper.pmcid)
        if epmc_text:
            paper.full_text = epmc_text
            paper.full_text_source = "europe_pmc_xml"
            paper.access_source = "europe_pmc_xml"
            return paper

        # 4. Unpaywall OA PDF (strict %PDF- check; fails cleanly on 403/HTML)
        if paper.doi:
            upw_text = self._fetch_unpaywall_pdf(paper.doi)
            if upw_text:
                paper.full_text = upw_text
                paper.full_text_source = "unpaywall_pdf"
                paper.access_source = "unpaywall_pdf"
                return paper

        paper.full_text_source = "unavailable"
        paper.access_source = "unavailable"
        return paper

    def _fetch_local_pdf(self, pmid: str) -> Optional[str]:
        """Extract text from literature/paywalled_pdfs/PMID<id>.pdf if present."""
        if not self.local_pdf_dir.is_dir():
            return None
        for candidate in (
            self.local_pdf_dir / f"PMID{pmid}.pdf",
            self.local_pdf_dir / f"{pmid}.pdf",
        ):
            if candidate.is_file():
                text = _extract_pdf_text(candidate)
                if text:
                    return text
        return None

    def _fetch_europe_pmc_fulltext(self, pmid: str, pmcid: Optional[str] = None) -> Optional[str]:
        """Fetch fullTextXML from Europe PMC with 2-attempt retry on transient HTTP 503."""
        resolved_pmcid = pmcid.strip().upper() if pmcid else None
        if not resolved_pmcid:
            for attempt in range(2):
                try:
                    resp = requests.get(
                        EUROPE_PMC_SEARCH_URL,
                        params={"query": f"EXT_ID:{pmid} AND SRC:MED", "format": "json", "resultType": "lite"},
                        headers={"User-Agent": PDF_USER_AGENT},
                        timeout=15,
                    )
                    if resp.status_code == 503 and attempt == 0:
                        time.sleep(1.0)
                        continue
                    if resp.status_code != 200:
                        return None
                    results = (resp.json().get("resultList") or {}).get("result") or []
                    for item in results:
                        cand = (item.get("pmcid") or "").strip().upper()
                        if cand:
                            resolved_pmcid = cand if cand.startswith("PMC") else f"PMC{cand}"
                            break
                    break
                except Exception:
                    return None
        if not resolved_pmcid:
            return None

        for attempt in range(2):
            try:
                resp = requests.get(
                    EUROPE_PMC_FULLTEXT_URL.format(pmcid=resolved_pmcid),
                    headers={"User-Agent": PDF_USER_AGENT},
                    timeout=30,
                )
                if resp.status_code == 503 and attempt == 0:
                    time.sleep(1.0)
                    continue
                if resp.status_code != 200:
                    return None
                text = _extract_text_from_pmc_xml(resp.text)
                return text or None
            except Exception:
                return None
        return None

    def _fetch_unpaywall_pdf(self, doi: str) -> Optional[str]:
        """Download Unpaywall OA PDF to a temp file, verify `%PDF-` bytes, extract text, and clean up."""
        pdf_url = lookup_unpaywall_pdf_url(doi, email=self.unpaywall_email)
        if not pdf_url:
            return None
        tmp_path: Optional[Path] = None
        try:
            resp = requests.get(
                pdf_url,
                headers={"User-Agent": PDF_USER_AGENT},
                timeout=30,
                allow_redirects=True,
                stream=True,
            )
            try:
                if resp.status_code != 200:
                    return None
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                    tmp_path = Path(tf.name)
                    head = b""
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        if len(head) < 5:
                            head += chunk[: 5 - len(head)]
                            if len(head) >= 5 and not head.startswith(b"%PDF-"):
                                return None
                        tf.write(chunk)
                    if not head.startswith(b"%PDF-"):
                        return None
            finally:
                resp.close()
            return _extract_pdf_text(tmp_path)
        except Exception:
            return None
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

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
