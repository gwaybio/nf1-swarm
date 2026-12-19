"""Offline unit tests for scripts/plot_scope_drift.py."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import plot_scope_drift as psd  # noqa: E402


SAMPLE_EFETCH_XML = """<?xml version="1.0" encoding="UTF-8"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation Status="MEDLINE">
      <PMID Version="1">25108383</PMID>
      <Article>
        <ArticleTitle>PRC2 loss amplifies <i>Ras</i>-driven transcription and confers sensitivity to BRD4-based therapies.</ArticleTitle>
        <Abstract>
          <AbstractText Label="BACKGROUND">Malignant peripheral nerve sheath tumors (MPNSTs) arise in NF1 patients.</AbstractText>
          <AbstractText Label="RESULTS">SUZ12 and EED loss cooperates with neurofibromin deficiency.</AbstractText>
        </Abstract>
      </Article>
      <MeshHeadingList>
        <MeshHeading>
          <DescriptorName UI="D009442" MajorTopicYN="N">Nerve Sheath Neoplasms</DescriptorName>
          <QualifierName UI="Q000235" MajorTopicYN="Y">genetics</QualifierName>
        </MeshHeading>
        <MeshHeading>
          <DescriptorName UI="D009456" MajorTopicYN="Y">Neurofibromatosis 1</DescriptorName>
        </MeshHeading>
        <MeshHeading>
          <DescriptorName UI="D006801" MajorTopicYN="N">Humans</DescriptorName>
        </MeshHeading>
      </MeshHeadingList>
      <KeywordList>
        <Keyword MajorTopicYN="N">MPNST</Keyword>
        <Keyword MajorTopicYN="N">PRC2</Keyword>
      </KeywordList>
    </MedlineCitation>
  </PubmedArticle>
  <PubmedBookArticle>
    <BookDocument>
      <PMID Version="1">20301288</PMID>
      <Book>
        <BookTitle>GeneReviews</BookTitle>
      </Book>
      <ArticleTitle>Neurofibromatosis 1</ArticleTitle>
      <Abstract>
        <AbstractText>Neurofibromatosis 1 (NF1) is characterized by cafe-au-lait macules and neurofibromas.</AbstractText>
      </Abstract>
      <KeywordList>
        <Keyword>NF1</Keyword>
      </KeywordList>
    </BookDocument>
  </PubmedBookArticle>
</PubmedArticleSet>
"""


def test_parse_efetch_xml_articles_and_book_articles():
    parsed = psd.parse_efetch_xml(SAMPLE_EFETCH_XML)
    assert set(parsed.keys()) == {"25108383", "20301288"}

    art = parsed["25108383"]
    assert "PRC2 loss amplifies Ras-driven transcription" in art.title
    assert "SUZ12 and EED loss cooperates with neurofibromin" in art.abstract
    assert "Neurofibromatosis 1" in art.mesh_descriptors
    assert "Nerve Sheath Neoplasms" in art.major_mesh_descriptors
    assert "Neurofibromatosis 1" in art.major_mesh_descriptors
    assert "Humans" not in art.major_mesh_descriptors
    assert art.keywords == ("MPNST", "PRC2")

    book = parsed["20301288"]
    assert book.title == "Neurofibromatosis 1"
    assert "cafe-au-lait" in book.abstract
    assert book.keywords == ("NF1",)
    assert psd.parse_efetch_xml("") == {}


def test_extract_pmid_from_issue_and_queue_parsing():
    issues = [
        {
            "number": 188,
            "state": "OPEN",
            "title": "[DIRK] Read: Messiaen L - Molecular Diagnosis for NF1 (Springer book chapter)",
            "body": "**PMID:** none (book chapter; see related PMID:34012067)",
        },
        {
            "number": 24,
            "state": "CLOSED",
            "title": "[DIRK] Read: Legius E et al. 2021 — Revised NF1 diagnostic criteria — PMID:34012067",
            "body": "",
        },
        {
            "number": 39,
            "state": "OPEN",
            "title": "[DIRK] Read: Gutmann DH et al. 2017 — Neurofibromatosis type 1",
            "body": "**Title:** Neurofibromatosis type 1\n**PMID:** 28230061\n",
        },
        {
            "number": 578,
            "state": "OPEN",
            "title": "[DIRK] Read: Walter MJ et al. (2009) — PNAS — OA",
            "body": "### PMID\n\n19651600\n",
        },
        {
            "number": 599,
            "state": "OPEN",
            "title": "[DIRK] Read: Duplicate of 24 — PMID:34012067",
            "body": "",
        },
        {
            "number": 10,
            "state": "CLOSED",
            "title": "[EMILY] Fix validator",
            "body": "PMID:99999999",
        },
    ]

    records = psd.parse_queue_issues(issues)
    assert [r.issue_number for r in records] == [24, 39, 188, 578]
    assert [r.pmid for r in records] == ["34012067", "28230061", None, "19651600"]


def test_parse_accepted_claims_archive_orders_by_earliest_claim():
    buf = io.BytesIO()
    files = {
        "claims/accepted/.gitkeep": b"",
        "claims/accepted/C0015.json": json.dumps(
            {"claim_id": "C0015", "source_pmid": "2116237", "source_title": "Xu 1990"}
        ).encode(),
        "claims/accepted/C0002.json": json.dumps(
            {"claim_id": "C0002", "source_pmid": "PMID:34012067", "source_title": "Legius 2021"}
        ).encode(),
        "claims/accepted/C0008.json": json.dumps(
            {"claim_id": "C0008", "source_pmid": "2116237", "source_title": "Xu 1990"}
        ).encode(),
        "claims/accepted/C0004.json": json.dumps(
            {"claim_id": "C0004", "source_pmid": "34012067"}
        ).encode(),
    }
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))

    records = psd.parse_accepted_claims_archive(buf.getvalue())
    assert [(r.pmid, r.first_claim_num, r.claim_count) for r in records] == [
        ("34012067", 2, 2),
        ("2116237", 8, 2),
    ]


@pytest.mark.parametrize(
    ("meta", "expected_category", "reason_prefix"),
    [
        # 1. Explicit NF1 MeSH -> core_nf1
        (
            psd.PaperMeta(
                pmid="1",
                title="Cognitive outcomes in children",
                mesh_descriptors=("Humans", "Neurofibromatosis 1", "Child"),
            ),
            "core_nf1",
            "mesh:Neurofibromatosis 1",
        ),
        # 2. De Raedt-style non-NF1 title with NF1/nerve sheath MeSH -> core_nf1
        (
            psd.PaperMeta(
                pmid="2",
                title="PRC2 loss amplifies Ras-driven transcription and confers sensitivity to BRD4-based therapies.",
                abstract="Loss of PRC2 in malignant peripheral nerve sheath tumors with NF1 loss.",
                mesh_descriptors=("Humans", "Nerve Sheath Neoplasms", "Polycomb Repressive Complex 2"),
            ),
            "core_nf1",
            "mesh:Nerve Sheath Neoplasms",
        ),
        # 3. Non-NF1 title with NF1 abstract and no sporadic cancer MeSH -> core_nf1
        (
            psd.PaperMeta(
                pmid="3",
                title="Carboplatin is effective therapy for young children with progressive optic pathway tumors.",
                abstract="We evaluated 50 children including 22 with NF1.",
                mesh_descriptors=("Humans", "Child", "Optic Nerve Neoplasms"),
            ),
            "core_nf1",
            "abstract_or_kw:NF1",
        ),
        # 4. Lauchle 2009-style Nf1 mouse model -> core_nf1
        (
            psd.PaperMeta(
                pmid="4",
                title="Response and resistance to MEK inhibition in leukaemias initiated by hyperactive Ras.",
                abstract="Includes tumours that have inactivated the Nf1 tumour suppressor encoding neurofibromin.",
                mesh_descriptors=("Animals", "Mice", "Leukemia, Myeloid, Acute", "ras Proteins"),
            ),
            "core_nf1",
            "model_nf1_abstract:NF1",
        ),
        # 5. Legius / SPRED1 in title -> core_nf1
        (
            psd.PaperMeta(
                pmid="5",
                title="Spred1 is required for synaptic plasticity and hippocampus-dependent learning.",
                mesh_descriptors=("Animals", "Mice", "Synaptic Transmission"),
            ),
            "core_nf1",
            "title:SPRED1",
        ),
        # 6. Sporadic melanoma with somatic NF1 in abstract -> flagged_drift
        (
            psd.PaperMeta(
                pmid="6",
                title="A landscape of driver mutations in melanoma.",
                abstract="Whole-exome sequencing of 121 human melanomas identified BRAF, NRAS, RAC1, and somatic NF1 mutations.",
                mesh_descriptors=("Humans", "Melanoma", "Mutation", "Exome"),
            ),
            "flagged_drift",
            "sporadic_cancer_mesh:Melanoma",
        ),
        # 7. Sporadic adult AML -> flagged_drift
        (
            psd.PaperMeta(
                pmid="7",
                title="Acquired copy number alterations in adult acute myeloid leukemia genomes.",
                abstract="Paired normal and tumor DNA from 86 adult patients with de novo AML.",
                mesh_descriptors=("Humans", "Adult", "Leukemia, Myeloid, Acute"),
            ),
            "flagged_drift",
            "sporadic_cancer_mesh:Leukemia, Myeloid, Acute",
        ),
        # 8. Off-topic preschool QoL paper (zero NF1/model/pathway signal) -> flagged_drift
        (
            psd.PaperMeta(
                pmid="8",
                title="Validating a generic health-related quality of life questionnaire in healthy preschool children.",
                abstract="Survey of 420 preschool families assessing sleep, play, and school readiness.",
                mesh_descriptors=("Humans", "Child, Preschool", "Quality of Life", "Surveys and Questionnaires"),
            ),
            "flagged_drift",
            "no_nf1_signal",
        ),
        # 9. Word-boundary check: HNF1 / NF1A must NOT match NF1
        (
            psd.PaperMeta(
                pmid="9",
                title="Transcriptional regulation by HNF1 and NF1A in hepatocytes.",
                abstract="HNF1A and NF1B bind liver enhancers.",
                mesh_descriptors=("Humans", "Hepatocytes", "Transcription Factors"),
            ),
            "flagged_drift",
            "no_nf1_signal",
        ),
        # 10. NF1-adjacent Schwann cell / 17q11 paper without NF1 mention -> broad_model_or_pathway
        (
            psd.PaperMeta(
                pmid="10",
                title="Mast cells contribute to axon-glial dissociation in peripheral nerve.",
                abstract="EGFR expression in murine Schwann cells models peripheral nerve tumorigenesis.",
                mesh_descriptors=("Animals", "Mice", "Schwann Cells", "Peripheral Nerves"),
            ),
            "broad_model_or_pathway",
            "broad_mesh:Schwann Cells",
        ),
        # 11. 17q11 / RAS-GAP locus biology without NF1 mention -> broad_model_or_pathway
        (
            psd.PaperMeta(
                pmid="11",
                title="Physical mapping of human chromosome 17q11.2 breakpoints.",
                abstract="High-resolution yeast artificial chromosome contig across 17q11.2.",
                mesh_descriptors=("Humans", "Physical Chromosome Mapping"),
            ),
            "broad_model_or_pathway",
            "broad_text:17q11/Chr17",
        ),
        # 12. NF1-overlap RASopathy differential diagnosis (RASopathies + SPRED1/NF1) -> core_nf1
        (
            psd.PaperMeta(
                pmid="12",
                title="Clinical spectrum and molecular differential diagnosis of RASopathies.",
                abstract="We compare germline NF1, SPRED1 (Legius syndrome), and PTPN11 cohorts for diagnostic overlap.",
                mesh_descriptors=("Humans", "RASopathies", "Noonan Syndrome", "Leukemia, Myeloid, Acute"),
            ),
            "core_nf1",
            "rasopathy_nf1_overlap:NF1",
        ),
        # 13. NF1-Noonan syndrome overlap / Watson syndrome -> core_nf1
        (
            psd.PaperMeta(
                pmid="13",
                title="Neurofibromatosis-Noonan syndrome phenotype and genotype correlation.",
                abstract="NF1-Noonan overlap and Watson syndrome share allelic mutations.",
                mesh_descriptors=("Humans", "Noonan Syndrome"),
            ),
            "core_nf1",
            "title:neurofibrom*",
        ),
        # 14. Pure standalone Noonan/RASopathy without NF1/SPRED1/Legius signal -> broad_model_or_pathway
        (
            psd.PaperMeta(
                pmid="14",
                title="PTPN11 gain-of-function mutations in Noonan syndrome.",
                abstract="SHP2 phosphatase activation drives congenital heart defects in Noonan patients.",
                mesh_descriptors=("Humans", "Noonan Syndrome", "RASopathies"),
            ),
            "broad_model_or_pathway",
            "broad_mesh:Noonan Syndrome",
        ),
        # 15. Drosophila dNf1 model in title -> core_nf1
        (
            psd.PaperMeta(
                pmid="15",
                title="Circadian output and growth defects in Drosophila dNf1 mutants.",
                abstract="Loss of dNf1 disrupts cAMP homeostasis.",
                mesh_descriptors=("Animals", "Drosophila melanogaster", "Circadian Rhythm"),
            ),
            "core_nf1",
            "title:NF1",
        ),
        # 16. Drosophila Nf1 model in abstract (non-NF1 title) -> core_nf1
        (
            psd.PaperMeta(
                pmid="16",
                title="Ras/cAMP signaling controls body size and tumor overgrowth in Drosophila.",
                abstract="Inactivation of Drosophila neurofibromin (Nf1) causes hyperactive Ras signaling.",
                mesh_descriptors=("Animals", "Drosophila melanogaster", "Sarcoma"),
            ),
            "core_nf1",
            "model_nf1_abstract:NF1",
        ),
        # 17. Yeast IRA1/IRA2 model studying neurofibromin/NF1 -> core_nf1
        (
            psd.PaperMeta(
                pmid="17",
                title="Functional complementation of yeast IRA1 and IRA2 Ras-GAP mutants.",
                abstract="The catalytic GAP-related domain of human neurofibromin rescues Saccharomyces cerevisiae ira1/ira2 loss.",
                mesh_descriptors=("Saccharomyces cerevisiae", "Saccharomyces cerevisiae Proteins", "ras Proteins"),
            ),
            "core_nf1",
            "model_nf1_abstract:neurofibromin",
        ),
        # 18. Pure yeast IRA1/IRA2 without explicit NF1/neurofibromin signal -> broad_model_or_pathway
        (
            psd.PaperMeta(
                pmid="18",
                title="IRA1, an inhibitory regulator of the RAS-cyclic AMP pathway in Saccharomyces cerevisiae.",
                abstract="Disruption of IRA1 elevates intracellular cAMP in budding yeast.",
                mesh_descriptors=("Saccharomyces cerevisiae", "Cyclic AMP"),
            ),
            "broad_model_or_pathway",
            "broad_text:IRA1/IRA2",
        ),
        # 19. Word-boundary check: yeast DNF1 phospholipid flippase must NOT match dNf1/NF1
        (
            psd.PaperMeta(
                pmid="19",
                title="Phospholipid translocation by yeast DNF1 and DNF2 P4-ATPases.",
                abstract="DNF1 mediates membrane asymmetry in budding yeast.",
                mesh_descriptors=("Saccharomyces cerevisiae", "Adenosine Triphosphatases"),
            ),
            "flagged_drift",
            "no_nf1_signal",
        ),
    ],
)
def test_classify_paper_edge_cases(meta, expected_category, reason_prefix):
    category, reason = psd.classify_paper(meta)
    assert category == expected_category
    assert reason.startswith(reason_prefix)


def test_bin_records_exact_and_partial_trailing():
    exact = psd.bin_records(list(range(200)), bin_size=100)
    assert [len(b) for b in exact] == [100, 100]

    partial = psd.bin_records(list(range(254)), bin_size=100)
    assert [len(b) for b in partial] == [100, 100, 54]

    assert psd.bin_records([], bin_size=100) == []
    with pytest.raises(ValueError):
        psd.bin_records([1, 2], bin_size=0)


def test_summarize_cohorts_and_flagged_open_issues():
    queue = [
        psd.QueueRecord(issue_number=14, state="CLOSED", title="Xu 1990", pmid="1"),
        psd.QueueRecord(issue_number=50, state="OPEN", title="Schwann", pmid="2"),
        psd.QueueRecord(issue_number=99, state="CLOSED", title="Melanoma closed", pmid="3"),
        psd.QueueRecord(issue_number=120, state="OPEN", title="Melanoma open", pmid="4"),
    ]
    corpus = [
        psd.CorpusRecord(pmid="1", first_claim_num=1, claim_count=12),
        psd.CorpusRecord(pmid="2", first_claim_num=15, claim_count=5),
    ]
    metadata = {
        "1": psd.PaperMeta(pmid="1", title="NF1 gene", mesh_descriptors=("Neurofibromatosis 1",)),
        "2": psd.PaperMeta(pmid="2", title="Schwann cells", mesh_descriptors=("Schwann Cells",)),
        "3": psd.PaperMeta(pmid="3", title="Melanoma A", mesh_descriptors=("Melanoma",)),
        "4": psd.PaperMeta(pmid="4", title="Melanoma B", mesh_descriptors=("Melanoma",)),
    }

    q_cohorts = psd.summarize_queue_cohorts(queue, metadata, bin_size=2)
    assert len(q_cohorts) == 2
    assert (q_cohorts[0].core_nf1, q_cohorts[0].broad_model_or_pathway, q_cohorts[0].flagged_drift) == (1, 1, 0)
    assert (q_cohorts[0].start_issue, q_cohorts[0].end_issue) == (14, 50)
    assert (q_cohorts[1].flagged_drift, q_cohorts[1].drift_pct) == (2, 100.0)

    flagged_open = psd.collect_flagged_open_issues(q_cohorts)
    assert len(flagged_open) == 1
    assert flagged_open[0]["issue_number"] == 120
    assert flagged_open[0]["wave"] == 2
    assert flagged_open[0]["pmid"] == "4"

    c_cohorts = psd.summarize_corpus_cohorts(corpus, metadata, bin_size=100)
    assert len(c_cohorts) == 1
    assert c_cohorts[0].total == 2
    assert c_cohorts[0].total_claims == 17
    assert c_cohorts[0].drift_pct == 0.0


@pytest.mark.skipif(
    importlib.util.find_spec("matplotlib") is None,
    reason="matplotlib is installed only with `--extra docs`",
)
def test_render_figure_offline_smoke(tmp_path):
    q_cohorts = [
        psd.CohortStats(
            wave_index=1,
            start_rank=1,
            end_rank=100,
            total=100,
            core_nf1=99,
            broad_model_or_pathway=1,
            flagged_drift=0,
            start_issue=14,
            end_issue=233,
        ),
        psd.CohortStats(
            wave_index=2,
            start_rank=101,
            end_rank=160,
            total=60,
            core_nf1=45,
            broad_model_or_pathway=3,
            flagged_drift=12,
            start_issue=234,
            end_issue=410,
        ),
    ]
    c_cohorts = [
        psd.CohortStats(
            wave_index=1,
            start_rank=1,
            end_rank=100,
            total=100,
            core_nf1=98,
            broad_model_or_pathway=1,
            flagged_drift=1,
            total_claims=1500,
        ),
    ]
    outpath = tmp_path / "scope_drift.png"
    outpath2 = tmp_path / "scope_drift_repeat.png"
    psd.render_figure(
        q_cohorts,
        c_cohorts,
        outpath,
        threshold=15.0,
        bin_size=100,
        as_of_date="2026-12-12",
    )
    psd.render_figure(
        q_cohorts,
        c_cohorts,
        outpath2,
        threshold=15.0,
        bin_size=100,
        as_of_date="2026-12-12",
    )
    assert outpath.is_file()
    raw = outpath.read_bytes()
    assert len(raw) > 10_000
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    assert raw == outpath2.read_bytes()


def test_consolidate_cohorts_keeps_small_and_merges_history_above_four():
    def _wave(i: int) -> psd.CohortStats:
        return psd.CohortStats(
            wave_index=i,
            start_rank=(i - 1) * 100 + 1,
            end_rank=i * 100,
            total=100,
            core_nf1=90 - i,
            broad_model_or_pathway=5,
            flagged_drift=5 + i,
            total_claims=1000 + i,
            start_issue=i * 10,
            end_issue=i * 10 + 9,
        )

    # <= 4 waves: returned unchanged
    four = [_wave(i) for i in range(1, 5)]
    kept = psd.consolidate_cohorts(four, max_bars=4)
    assert len(kept) == 4
    assert all(c.consolidated_end_wave is None for c in kept)

    # 7 waves: Bar 1 merges waves 1-4, Bars 2-4 keep waves 5, 6, 7 individually
    seven = [_wave(i) for i in range(1, 8)]
    merged = psd.consolidate_cohorts(seven, max_bars=4)
    assert len(merged) == 4
    hist = merged[0]
    assert hist.wave_index == 1
    assert hist.consolidated_end_wave == 4
    assert (hist.start_rank, hist.end_rank, hist.total) == (1, 400, 400)
    assert (hist.start_issue, hist.end_issue) == (10, 49)
    assert hist.core_nf1 == sum(w.core_nf1 for w in seven[:4])
    assert hist.broad_model_or_pathway == sum(w.broad_model_or_pathway for w in seven[:4])
    assert hist.flagged_drift == sum(w.flagged_drift for w in seven[:4])
    assert hist.total_claims == sum(w.total_claims for w in seven[:4])
    assert [c.wave_index for c in merged[1:]] == [5, 6, 7]
    assert all(c.consolidated_end_wave is None for c in merged[1:])
