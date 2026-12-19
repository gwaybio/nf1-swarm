"""Offline unit tests for literature/fetcher.py.

Covers:
  - PubMed XML parsing with <ReferenceList> <ArticleId> entries (never overwriting the paper's own DOI/PMCID)
  - PMC full-text XML extraction across JATS namespaces (OAI-PMH 1.1/1.4) and un-namespaced efetch XML
  - Publisher-restricted / OAI-PMH error PMC XML returning None (never treating abstract-only as full text)
  - _fetch_pmc_fulltext E-utilities primary + OAI-PMH fallback
  - check_pmc_availability reading NCBI esummary JSON `articleids`
"""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("literature_fetcher", _ROOT / "literature" / "fetcher.py")
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)

ENTREZ_BASE = _MOD.ENTREZ_BASE
PMC_OA_BASE = _MOD.PMC_OA_BASE
PaperFetcher = _MOD.PaperFetcher
_extract_pmcid_from_esummary = _MOD._extract_pmcid_from_esummary
_extract_text_from_pmc_xml = _MOD._extract_text_from_pmc_xml
_parse_pubmed_xml = _MOD._parse_pubmed_xml


PUBMED_XML_WITH_REFERENCES = """<?xml version="1.0" ?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID Version="1">36684394</PMID>
      <Article>
        <Journal>
          <JournalIssue>
            <PubDate>
              <Year>2023</Year>
              <Month>Feb</Month>
              <Day>01</Day>
            </PubDate>
          </JournalIssue>
          <Title>EClinicalMedicine</Title>
        </Journal>
        <ArticleTitle>ERN GENTURIS tumour surveillance guidelines for <i>NF1</i> patients.</ArticleTitle>
        <Abstract>
          <AbstractText Label="BACKGROUND">Neurofibromatosis type 1 (<i>NF1</i>) predisposes to tumours.</AbstractText>
          <AbstractText Label="FINDINGS">Surveillance guidelines were established.</AbstractText>
        </Abstract>
        <AuthorList>
          <Author>
            <LastName>Carton</LastName>
            <ForeName>Charlotte</ForeName>
          </Author>
          <Author>
            <LastName>Evans</LastName>
            <ForeName>D Gareth</ForeName>
          </Author>
        </AuthorList>
        <ELocationID EIdType="doi" ValidYN="Y">10.1016/j.eclinm.2022.101818</ELocationID>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">36684394</ArticleId>
        <ArticleId IdType="pmc">PMC9845795</ArticleId>
        <ArticleId IdType="doi">10.1016/j.eclinm.2022.101818</ArticleId>
        <ArticleId IdType="pii">S2589-5370(22)00547-8</ArticleId>
      </ArticleIdList>
      <ReferenceList>
        <Reference>
          <Citation>First cited reference.</Citation>
          <ArticleIdList>
            <ArticleId IdType="pubmed">11111111</ArticleId>
            <ArticleId IdType="pmc">PMC1111111</ArticleId>
            <ArticleId IdType="doi">10.1000/ref.one</ArticleId>
          </ArticleIdList>
        </Reference>
        <Reference>
          <Citation>Last cited reference.</Citation>
          <ArticleIdList>
            <ArticleId IdType="pubmed">32345735</ArticleId>
            <ArticleId IdType="pmc">PMC6478401</ArticleId>
            <ArticleId IdType="doi">10.1212/WNL.0000000000009458</ArticleId>
          </ArticleIdList>
        </Reference>
      </ReferenceList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""

PUBMED_XML_NO_OWN_IDS_WITH_REFERENCES = """<?xml version="1.0" ?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID Version="1">99999999</PMID>
      <Article>
        <Journal>
          <JournalIssue>
            <PubDate>
              <Year>1990</Year>
              <Month>07</Month>
            </PubDate>
          </JournalIssue>
          <Title>Example Journal</Title>
        </Journal>
        <ArticleTitle>Older NF1 paper without DOI or PMCID.</ArticleTitle>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">99999999</ArticleId>
      </ArticleIdList>
      <ReferenceList>
        <Reference>
          <ArticleIdList>
            <ArticleId IdType="pmc">PMC5555555</ArticleId>
            <ArticleId IdType="doi">10.1000/cited.paper</ArticleId>
          </ArticleIdList>
        </Reference>
      </ReferenceList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""

PUBMED_XML_ELOCATION_DOI_FALLBACK = """<?xml version="1.0" ?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <Article>
        <ArticleTitle>ELocationID DOI fallback test</ArticleTitle>
        <ELocationID EIdType="doi" ValidYN="Y">10.1056/NEJMoa1912735</ELocationID>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">32187457</ArticleId>
      </ArticleIdList>
      <ReferenceList>
        <Reference>
          <ArticleIdList>
            <ArticleId IdType="doi">10.1000/wrong.ref.doi</ArticleId>
          </ArticleIdList>
        </Reference>
      </ReferenceList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""

LONG_BODY_SENTENCE = (
    "Neurofibromatosis type 1 is an autosomal dominant tumour predisposition syndrome "
    "caused by pathogenic variants in the NF1 gene encoding neurofibromin, a RAS GTPase-activating protein "
    "that negatively regulates RAS-MAPK signalling across neural crest-derived tissues."
)


def _make_oai_pmh_pmc_xml(jats_ns: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
  <GetRecord>
    <record>
      <header>
        <identifier>oai:pubmedcentral.nih.gov:9845795</identifier>
      </header>
      <metadata>
        <article xmlns="{jats_ns}">
          <front>
            <article-meta>
              <abstract>
                <sec>
                  <title>Summary</title>
                  <p>Concise summary of <i>NF1</i> surveillance recommendations.</p>
                </sec>
              </abstract>
            </article-meta>
          </front>
          <body>
            <sec>
              <title>Introduction</title>
              <p>{LONG_BODY_SENTENCE}</p>
              <sec>
                <title>Clinical Scope</title>
                <p>Unique nested subsection phrase for deduplication check.</p>
              </sec>
            </sec>
            <table-wrap>
              <table>
                <thead><tr><th>Tumour</th><th>Modality</th></tr></thead>
                <tbody><tr><td>OPG</td><td>Ophthalmological assessment</td></tr></tbody>
              </table>
            </table-wrap>
          </body>
          <back>
            <ref-list>
              <title>References</title>
              <ref><mixed-citation>Reference text that should not pollute body.</mixed-citation></ref>
            </ref-list>
          </back>
        </article>
      </metadata>
    </record>
  </GetRecord>
</OAI-PMH>
"""


EFETCH_PMC_XML = f"""<?xml version="1.0" ?>
<pmc-articleset>
  <article dtd-version="1.4">
    <front>
      <article-meta>
        <abstract>
          <sec>
            <title>Summary</title>
            <p>Concise summary of <i>NF1</i> surveillance recommendations.</p>
          </sec>
        </abstract>
      </article-meta>
    </front>
    <body>
      <sec>
        <title>Introduction</title>
        <p>{LONG_BODY_SENTENCE}</p>
        <sec>
          <title>Clinical Scope</title>
          <p>Unique nested subsection phrase for deduplication check.</p>
        </sec>
      </sec>
      <table-wrap>
        <table>
          <thead><tr><th>Tumour</th><th>Modality</th></tr></thead>
          <tbody><tr><td>OPG</td><td>Ophthalmological assessment</td></tr></tbody>
        </table>
      </table-wrap>
    </body>
  </article>
</pmc-articleset>
"""

RESTRICTED_PMC_XML = f"""<?xml version="1.0" ?>
<pmc-articleset>
  <article>
    <front>
      <article-meta>
        <abstract>
          <p>{LONG_BODY_SENTENCE} {LONG_BODY_SENTENCE}</p>
        </abstract>
      </article-meta>
    </front>
    <!-- The publisher of this article does not allow downloading of the full text in XML form. -->
  </article>
</pmc-articleset>
"""

OAI_PMH_ERROR_XML = """<?xml version="1.0" encoding="UTF-8"?>
<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
  <error code="cannotDisseminateFormat">The metadata format identified by the value given for the metadataPrefix argument is not supported.</error>
</OAI-PMH>
"""


# ── PubMed XML parsing tests ──────────────────────────────────────────────────


def test_parse_pubmed_xml_ignores_reference_list_article_ids():
    paper = _parse_pubmed_xml(PUBMED_XML_WITH_REFERENCES, "36684394")
    assert paper.pmid == "36684394"
    assert paper.pmcid == "PMC9845795"
    assert paper.doi == "10.1016/j.eclinm.2022.101818"
    assert paper.title == "ERN GENTURIS tumour surveillance guidelines for NF1 patients."
    assert "Neurofibromatosis type 1 (NF1) predisposes to tumours." in paper.abstract
    assert "Surveillance guidelines were established." in paper.abstract
    assert paper.authors == ["Carton Charlotte", "Evans D Gareth"]
    assert paper.journal == "EClinicalMedicine"
    assert paper.year == 2023
    assert paper.pubdate == "2023-02-01"


def test_parse_pubmed_xml_does_not_leak_reference_ids_when_paper_has_none():
    paper = _parse_pubmed_xml(PUBMED_XML_NO_OWN_IDS_WITH_REFERENCES, "PMID:99999999")
    assert paper.pmid == "99999999"
    assert paper.pmcid is None
    assert paper.doi is None
    assert paper.year == 1990
    assert paper.pubdate == "1990-07-01"


def test_parse_pubmed_xml_falls_back_to_elocation_doi():
    paper = _parse_pubmed_xml(PUBMED_XML_ELOCATION_DOI_FALLBACK, "32187457")
    assert paper.doi == "10.1056/NEJMoa1912735"
    assert paper.pmcid is None


def test_parse_pubmed_xml_malformed_returns_minimal_paper():
    paper = _parse_pubmed_xml("<not valid xml", "36684394")
    assert paper.pmid == "36684394"
    assert paper.doi is None
    assert paper.pmcid is None


# ── PMC XML extraction tests ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "jats_ns",
    [
        "https://jats.nlm.nih.gov/ns/archiving/1.4/",
        "https://jats.nlm.nih.gov/ns/archiving/1.1/",
        "http://jats.nlm.nih.gov/ns/archiving/1.2/",
    ],
)
def test_extract_text_from_namespaced_pmc_oai_pmh_xml(jats_ns):
    text = _extract_text_from_pmc_xml(_make_oai_pmh_pmc_xml(jats_ns))
    assert text is not None
    assert "Concise summary of NF1 surveillance recommendations." in text
    assert LONG_BODY_SENTENCE in text
    assert "OPG | Ophthalmological assessment" in text
    # Nested <sec> blocks must not be duplicated
    assert text.count("Unique nested subsection phrase for deduplication check.") == 1
    assert text.count(LONG_BODY_SENTENCE) == 1
    # Back-matter references are excluded
    assert "Reference text that should not pollute body." not in text


def test_extract_text_matches_across_efetch_and_namespaced_oai_pmh():
    efetch_text = _extract_text_from_pmc_xml(EFETCH_PMC_XML)
    oai_text = _extract_text_from_pmc_xml(
        _make_oai_pmh_pmc_xml("https://jats.nlm.nih.gov/ns/archiving/1.4/")
    )
    assert efetch_text is not None
    assert efetch_text == oai_text


def test_extract_text_rejects_restricted_abstract_only_pmc_xml():
    assert _extract_text_from_pmc_xml(RESTRICTED_PMC_XML) is None


def test_extract_text_rejects_oai_pmh_error_and_stub_body():
    assert _extract_text_from_pmc_xml(OAI_PMH_ERROR_XML) is None
    stub_xml = f"""<article>
      <front><article-meta><abstract><p>{LONG_BODY_SENTENCE}</p></abstract></article-meta></front>
      <body><p>Short stub.</p></body>
    </article>"""
    assert _extract_text_from_pmc_xml(stub_xml) is None
    assert _extract_text_from_pmc_xml("<broken") is None


# ── check_pmc_availability & esummary parsing tests ───────────────────────────


def test_extract_pmcid_from_esummary_articleids():
    record = {
        "uid": "36684394",
        "articleids": [
            {"idtype": "pubmed", "idtypen": 1, "value": "36684394"},
            {"idtype": "pmc", "idtypen": 8, "value": "PMC9845795"},
            {"idtype": "pmcid", "idtypen": 5, "value": "pmc-id: PMC9845795;"},
            {"idtype": "doi", "idtypen": 3, "value": "10.1016/j.eclinm.2022.101818"},
        ],
    }
    assert _extract_pmcid_from_esummary(record) == "PMC9845795"


def test_extract_pmcid_from_esummary_variants():
    # Only formatted pmcid entry present
    assert (
        _extract_pmcid_from_esummary(
            {"articleids": [{"idtype": "pmcid", "value": "pmc-id: PMC7305659;"}]}
        )
        == "PMC7305659"
    )
    # Numeric pmc value gets PMC prefix
    assert (
        _extract_pmcid_from_esummary(
            {"articleids": [{"idtype": "pmc", "value": "9845795"}]}
        )
        == "PMC9845795"
    )
    # No PMC entry returns None
    assert (
        _extract_pmcid_from_esummary(
            {
                "articleids": [
                    {"idtype": "pubmed", "value": "2339021"},
                    {"idtype": "doi", "value": "10.1016/0304-3959(90)91055-N"},
                ]
            }
        )
        is None
    )
    assert _extract_pmcid_from_esummary({}) is None


def test_check_pmc_availability_uses_esummary_articleids(monkeypatch):
    fetcher = PaperFetcher(rate_limit=0)
    calls = []

    def fake_get(url, params=None, timeout=30):
        calls.append((url, params))
        payload = {
            "result": {
                "uids": ["36684394"],
                "36684394": {
                    "uid": "36684394",
                    "articleids": [
                        {"idtype": "pubmed", "value": "36684394"},
                        {"idtype": "pmc", "value": "PMC9845795"},
                    ],
                },
            }
        }
        return SimpleNamespace(json=lambda: payload)

    monkeypatch.setattr(fetcher, "_get", fake_get)
    assert fetcher.check_pmc_availability("PMID:36684394") == "PMC9845795"
    assert calls[0][0] == f"{ENTREZ_BASE}/esummary.fcgi"
    assert calls[0][1]["id"] == "36684394"


# ── _fetch_pmc_fulltext & PaperFetcher.fetch offline flow tests ───────────────


def test_fetch_pmc_fulltext_falls_back_to_oai_pmh(monkeypatch):
    fetcher = PaperFetcher(rate_limit=0)
    urls = []

    def fake_get(url, params=None, timeout=30):
        urls.append((url, params))
        if url == f"{ENTREZ_BASE}/efetch.fcgi":
            raise RuntimeError("transient efetch failure")
        assert url == PMC_OA_BASE
        assert params["identifier"] == "oai:pubmedcentral.nih.gov:9845795"
        return SimpleNamespace(
            text=_make_oai_pmh_pmc_xml("https://jats.nlm.nih.gov/ns/archiving/1.4/")
        )

    monkeypatch.setattr(fetcher, "_get", fake_get)
    text = fetcher._fetch_pmc_fulltext("PMC9845795")
    assert text is not None
    assert LONG_BODY_SENTENCE in text
    assert len(urls) == 2


def test_fetch_end_to_end_offline(monkeypatch):
    fetcher = PaperFetcher(rate_limit=0)

    def fake_get(url, params=None, timeout=30):
        if params.get("db") == "pubmed":
            return SimpleNamespace(text=PUBMED_XML_WITH_REFERENCES)
        if params.get("db") == "pmc":
            assert params["id"] == "PMC9845795"
            return SimpleNamespace(text=EFETCH_PMC_XML)
        raise AssertionError(f"Unexpected call: {url} {params}")

    monkeypatch.setattr(fetcher, "_get", fake_get)
    paper = fetcher.fetch("36684394")
    assert paper.doi == "10.1016/j.eclinm.2022.101818"
    assert paper.pmcid == "PMC9845795"
    assert paper.has_full_text is True
    assert paper.full_text_source == "pmc"
    assert LONG_BODY_SENTENCE in paper.full_text


def test_fetch_marks_unavailable_when_pmc_xml_restricted(monkeypatch):
    fetcher = PaperFetcher(rate_limit=0)

    def fake_get(url, params=None, timeout=30):
        if params.get("db") == "pubmed":
            return SimpleNamespace(text=PUBMED_XML_WITH_REFERENCES)
        if params.get("db") == "pmc":
            return SimpleNamespace(text=RESTRICTED_PMC_XML)
        if url == PMC_OA_BASE:
            return SimpleNamespace(text=OAI_PMH_ERROR_XML)
        raise AssertionError(f"Unexpected call: {url} {params}")

    monkeypatch.setattr(fetcher, "_get", fake_get)
    monkeypatch.setattr(fetcher, "_fetch_europe_pmc_fulltext", lambda pmid, pmcid=None: None)
    monkeypatch.setattr(fetcher, "_fetch_unpaywall_pdf", lambda doi: None)
    paper = fetcher.fetch("36684394")
    assert paper.doi == "10.1016/j.eclinm.2022.101818"
    assert paper.pmcid == "PMC9845795"
    assert paper.has_full_text is False
    assert paper.full_text_source == "unavailable"
    assert paper.access_source == "unavailable"


# ── Ordered fallback chain: local PDF -> PMC -> Europe PMC -> Unpaywall ──────


def test_fetch_prefers_local_pdf_first(tmp_path, monkeypatch):
    (tmp_path / "PMID36684394.pdf").write_bytes(b"%PDF-1.4\nfake")
    fetcher = PaperFetcher(rate_limit=0, local_pdf_dir=tmp_path)

    def fake_get(url, params=None, timeout=30):
        if params and params.get("db") == "pubmed":
            return SimpleNamespace(text=PUBMED_XML_WITH_REFERENCES)
        raise AssertionError("Should not hit PMC/network when local PDF succeeds")

    monkeypatch.setattr(fetcher, "_get", fake_get)
    monkeypatch.setattr(_MOD, "_extract_pdf_text", lambda path: f"Extracted local text from {path.name}")
    paper = fetcher.fetch("36684394")
    assert paper.has_full_text is True
    assert paper.full_text_source == "local_pdf"
    assert paper.access_source == "local_pdf"
    assert "PMID36684394.pdf" in paper.full_text


def test_fetch_falls_back_to_europe_pmc_with_503_retry(monkeypatch):
    fetcher = PaperFetcher(rate_limit=0, local_pdf_dir=Path("/nonexistent/dir"))
    epmc_calls = []

    def fake_get(url, params=None, timeout=30):
        if params and params.get("db") == "pubmed":
            return SimpleNamespace(text=PUBMED_XML_WITH_REFERENCES)
        if params and params.get("db") == "pmc":
            return SimpleNamespace(text=RESTRICTED_PMC_XML)
        if url == PMC_OA_BASE:
            return SimpleNamespace(text=OAI_PMH_ERROR_XML)
        raise AssertionError(f"Unexpected _get call: {url} {params}")

    def fake_requests_get(url, params=None, headers=None, timeout=30, **kwargs):
        epmc_calls.append(url)
        if len(epmc_calls) == 1:
            return SimpleNamespace(status_code=503, text="Service Unavailable")
        return SimpleNamespace(status_code=200, text=EFETCH_PMC_XML)

    monkeypatch.setattr(fetcher, "_get", fake_get)
    monkeypatch.setattr(_MOD.requests, "get", fake_requests_get)
    monkeypatch.setattr(_MOD.time, "sleep", lambda _: None)
    paper = fetcher.fetch("36684394")
    assert len(epmc_calls) == 2
    assert paper.has_full_text is True
    assert paper.full_text_source == "europe_pmc_xml"
    assert paper.access_source == "europe_pmc_xml"
    assert LONG_BODY_SENTENCE in paper.full_text


def test_verify_pdf_url_handles_chunked_pdf_and_rejects_403_html(monkeypatch):
    class _FakeResp:
        def __init__(self, status_code: int, chunks: list[bytes]):
            self.status_code = status_code
            self._chunks = chunks

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=64):
            yield from self._chunks

        def close(self):
            pass

    # 1. Chunked 1-byte initial stream (like Frontiers) -> valid %PDF-
    monkeypatch.setattr(
        _MOD.requests,
        "get",
        lambda *a, **kw: _FakeResp(200, [b"%", b"P", b"D", b"F", b"-1.7\n"]),
    )
    assert _MOD.verify_pdf_url("https://www.frontiersin.org/example/pdf") is True

    # 2. HTTP 403 challenge -> rejected cleanly
    monkeypatch.setattr(
        _MOD.requests,
        "get",
        lambda *a, **kw: _FakeResp(403, [b"<!DOCTYPE html><html>Forbidden</html>"]),
    )
    assert _MOD.verify_pdf_url("https://www.oncotarget.com/article/123/pdf") is False

    # 3. HTTP 200 HTML landing page -> rejected cleanly
    monkeypatch.setattr(
        _MOD.requests,
        "get",
        lambda *a, **kw: _FakeResp(200, [b"<!DOCTYPE html><html>Paywall</html>"]),
    )
    assert _MOD.verify_pdf_url("https://publisher.example/article") is False


def test_fetch_falls_back_to_unpaywall_pdf_and_cleans_temp_file(monkeypatch):
    fetcher = PaperFetcher(rate_limit=0, local_pdf_dir=Path("/nonexistent/dir"))
    seen_tmp_paths: list[Path] = []

    def fake_get(url, params=None, timeout=30):
        if params and params.get("db") == "pubmed":
            return SimpleNamespace(text=PUBMED_XML_ELOCATION_DOI_FALLBACK)
        raise AssertionError(f"Unexpected _get call: {url} {params}")

    class _PdfResp:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=65536):
            yield b"%PDF-1.4\n"
            yield b"body bytes"

        def close(self):
            pass

    def fake_requests_get(url, params=None, headers=None, timeout=30, stream=False, **kwargs):
        if "unpaywall.org" in url:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"is_oa": True, "best_oa_location": {"url_for_pdf": "https://oa.example/paper.pdf"}},
            )
        if url == "https://oa.example/paper.pdf":
            return _PdfResp()
        raise AssertionError(f"Unexpected requests.get: {url}")

    def fake_extract(path: Path) -> str:
        seen_tmp_paths.append(path)
        assert path.is_file()
        assert path.read_bytes().startswith(b"%PDF-1.4")
        return "Full text extracted from Unpaywall PDF."

    monkeypatch.setattr(fetcher, "_get", fake_get)
    monkeypatch.setattr(fetcher, "_fetch_europe_pmc_fulltext", lambda pmid, pmcid=None: None)
    monkeypatch.setattr(_MOD.requests, "get", fake_requests_get)
    monkeypatch.setattr(_MOD, "_extract_pdf_text", fake_extract)

    paper = fetcher.fetch("32187457")
    assert paper.has_full_text is True
    assert paper.full_text_source == "unpaywall_pdf"
    assert paper.access_source == "unpaywall_pdf"
    assert "Unpaywall PDF" in paper.full_text
    assert len(seen_tmp_paths) == 1
    assert not seen_tmp_paths[0].exists()


def test_fetch_unpaywall_pdf_rejects_403_and_html_cleanly(monkeypatch):
    fetcher = PaperFetcher(rate_limit=0, local_pdf_dir=Path("/nonexistent/dir"))

    class _BlockedResp:
        def __init__(self, status_code: int, payload: bytes):
            self.status_code = status_code
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=65536):
            yield self._payload

        def close(self):
            pass

    for status, body in ((403, b"<!DOCTYPE html>"), (200, b"<html>not a pdf</html>")):
        def _make_get(s=status, b=body):
            def _get(url, **kw):
                if "unpaywall.org" in url:
                    return SimpleNamespace(
                        status_code=200,
                        json=lambda: {"is_oa": True, "best_oa_location": {"url_for_pdf": "https://blocked.example/p.pdf"}},
                    )
                return _BlockedResp(s, b)
            return _get

        monkeypatch.setattr(_MOD.requests, "get", _make_get())
        assert fetcher._fetch_unpaywall_pdf("10.1000/blocked") is None
