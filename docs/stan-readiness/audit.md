# Readiness audit · accepted records only

Pinned input: `8acc4d1f54dc8293ce42b30c66c5df59b7579bc0`. All 21,077 accepted JSON files parsed, with 1,646 distinct source PMIDs. No in-flight claims, external knowledge sources, graph builds or statistical fitting. This is a repository audit, not validation against full papers. Examples are purposive; none estimates the incidence of an error.

## Extraction vintage, not publication year

| First recorded extraction (2026) | Claims | Clinical ECO | Assay text | Signed triple* | Nonempty flags | CI/SE marker | Missing source tier |
|---|---:|---:|---:|---:|---:|---:|---:|
| Before Dec 10 | 81 | 31 | 13 | 23 | 7 | 6 | 24 |
| Dec 10–18 | 16,939 | 7,842 | 15,364 | 1,958 | 2,727 | 598 | 28 |
| Dec 19–24 | 4,057 | 2,798 | 3,485 | 603 | 136 | 208 | 124 |
| All | 21,077 | 10,671 | 18,862 | 2,584 | 2,870 | 812 | 176 |

*Polarity defaults to positive per schema. Bins separate the small pre-batch tail, main December batch and recent intake around the Dec 19 harness changes. Nine records have multiple extraction events; use the earliest. Dates are proxies, not proof of which version ran. Clinical case mix differs; missing fields can be inapplicable. Do not infer a trend or blame the current extractor. The harness treats an absent tier as primary. Missing means the key was not populated, not that the claim violated the contract. Confirm provenance before counting replication.*

## Which signals could start a review?

- All rows have PMIDs. 1,584 distinct lowercased, trimmed DOIs pair unambiguously to PMIDs where supplied (no observed one-to-many in either direction). Prefer a single report key, not two votes. This check cannot identify every alias or correction.
- C0009 is the sole populated `supporting_dois` list, with one item. No record reaches three. No numeric scores. Ten claims contain 17 `contradicted_by` entries, no reinforcement entries. Do not conclude other claims lack corroboration.
- Exact subject ID, predicate, object ID and polarity form 1,252 candidate keys: 1,005 with one PMID, 124 with two, 123 with three or more. No context matching yet. Of 2,584 triples, 54 are explicitly negative. Look across signs for related counterevidence. 18,493 claims have no triple; 815 PMIDs would disappear entirely from a triple-only screen.
- Flags on 2,103 claims cite another PMID present in the corpus, giving 304 distinct unordered publication pairs. They are **leads**, not verified dependence. Literal uppercase NCT mentions yield five codes in claims/quotes, none spanning multiple PMIDs. Including notes yields 23 codes, four spanning multiple PMIDs. The STARS example shows why co-mention cannot assign cohort membership.
- 812 claims mention a CI/SE-like token; 306 also match an effect token. The regex below can mistake acronyms for measurements, miss counts or nonstandard formats, and join unrelated endpoints. It does **not** measure poolability. No complete structured comparison and variance record was required by the claim schema. Corpus-wide counts of comparable families and independent estimates remain **unknown**, not zero.

## Read the records before grouping

| Slice | Reports and candidate families | Decision for this contrast |
|---|---|---|
| C0009 and its signed key | 21 claims, 10 PMIDs, only two claims matching the precision screen. #83 described an earlier single-study group. C0009 notes name PMID:32966737 as an erratum and describe C0116’s phase 1 paper as not yet in the graph; C0116 now exists. | Preserve the historical note, not its old count as current truth. A correction contributes zero new studies. Separate the C17998 survey and C18607 phase I results from the C0009 phase II endpoint. Independent total unresolved. |
| C18607 and C18608 (Dec 23) | Two claims, one report, one NCT04590235 family. C18607 includes investigator and central assessments of the same 16 participants, with two confidence intervals. C18608 reports a different longitudinal outcome. | One cohort, not three replications. Central review is independent assessment, not independent sampling. Keep assessment method, follow-up and endpoint distinct. |
| STARS / NCT00853580 | Four PMIDs mention it. C17169 parent comparison, C19682 reanalysis and C19863 ancillary subset form one candidate family across three reports. C15730 mentions it as a replication opportunity, not its own trial ID. | For sustained attention, one parent contrast with effect and interval; no extra independent contribution from the baseline or maze analyses. Retain the fourth paper separately pending comparison. All four examples are claim-only. |
| C0150 (NF106) | One report, one study. Overall sample and nested responders; no precision marker in the screened text. | Two populations, overlapping participants. Overall null and subgroup signal are not automatically contradictory. Do not count the same participants twice. |
| C2951 and C18012 | Two reports. The later claim flags follow-up of the earlier cohort. C2951 includes controls; C18012 compares lesion categories with odds ratios and intervals. | Linked family candidate, incompatible contrasts. Verify patient, lesion and control reuse before analysis. Precision alone does not resolve dependence. |
| C0032 and C17235 | Early biochemical readout vs recent computational network prediction. Different questions, both with methods. | Preserve method-specific evidence. A predicted interaction is not a biochemical replication. Not a quantitative group. |
| C14230 | Two dated contradictions attached to one source claim. | Retrieve opposing reports and check matched context before deciding conflict. Neither a negative count nor a confidence penalty follows automatically. |

## Replay

Run the following standard-library Python from the root of a clean worktree at the pinned input. It prints screens, not adjudications. Check the cited claim IDs in `claims/accepted` for hand-reviewed interpretations. For future comparisons retain the revision and same rules.

```python
from collections import Counter, defaultdict
from pathlib import Path
import json, re

D = {
    p.stem: json.loads(p.read_text())
    for p in sorted(Path("claims/accepted").glob("*.json"))
}
assert all(k == d["claim_id"] and d["source_pmid"] for k, d in D.items())


def vintage(d):
    first = min(i["date"] for i in d["curation_history"] if i["event"] == "extracted")
    return (
        "early"
        if first < "2026-12-10"
        else "middle"
        if first < "2026-12-19"
        else "recent"
    )


def triple(d):
    t = d.get("semantic_triple") or {}
    if t:
        return (
            t["subject_id"],
            t["predicate"],
            t["object_id"],
            t.get("result_polarity", "positive"),
        )


def text(d):
    return " ".join(d.get(k) or "" for k in ["claim_text", "source_quote"])


prec = r"(?i)\b(?:CI|SE|SEM|confidence interval[s]?|standard error[s]?)\b"
effect = r"(?i)\b(?:HR|OR(?=\s*[=:0-9])|RR|hazard ratio|risk ratio|odds ratio|mean difference|Cohen.s d)\b"
labels = defaultdict(Counter)
links = defaultdict(list)
identifiers = defaultdict(set)
pmids = defaultdict(set)
trials = defaultdict(set)
trials_in_text = defaultdict(set)
for k, d in D.items():
    p = d["source_pmid"]
    doi = (d.get("source_doi") or "").lower().strip()
    if doi:
        identifiers[doi].add(p)
        pmids[p].add(doi)
    if triple(d):
        links[triple(d)].append(k)
    for n in re.findall(r"\bNCT[0-9]{8}\b", text(d)):
        trials_in_text[n].add(p)
    for n in re.findall(r"\bNCT[0-9]{8}\b", text(d) + " " + (d.get("notes") or "")):
        trials[n].add(p)
    for label in [vintage(d), "all"]:
        c = labels[label]
        c["records"] += 1
        for key in [
            "assay",
            "assay_id",
            "semantic_triple",
            "supporting_dois",
            "independence_flags",
            "literature_history",
        ]:
            c[key] += bool(d.get(key))
        c["score"] += d.get("confidence_score") is not None
        c["3refs"] += len(d.get("supporting_dois") or []) >= 3
        c["precision"] += bool(re.search(prec, text(d)))
        c["both"] += bool(re.search(prec, text(d)) and re.search(effect, text(d)))
        c["missing_tier"] += not d.get("source_tier")
        c["clinical"] += d.get("evidence_type") == "ECO:0000180"
        c["multi_extraction"] += (
            sum(i["event"] == "extracted" for i in d["curation_history"]) > 1
        )
        c["negative"] += bool(triple(d) and triple(d)[-1] == "negative")


def pubs(ids):
    return {D[k]["source_pmid"] for k in ids}


print(dict(labels))
print(
    "PMIDs, DOI, DOI collisions, PMID collisions",
    len(pubs(D)),
    len(identifiers),
    sum(len(v) > 1 for v in identifiers.values()),
    sum(len(v) > 1 for v in pmids.values()),
)
for a in [trials_in_text, trials]:
    print("NCT strings, multiple papers", len(a), sum(len(v) > 1 for v in a.values()))
print(
    "signed groups by distinct PMIDs",
    Counter(min(3, len(pubs(v))) for v in links.values()),
)
print("groups, triple records", len(links), sum(map(len, links.values())))
print(
    "history",
    Counter(e["event"] for d in D.values() for e in d.get("literature_history", [])),
)
print(
    "additional",
    [(k, d["supporting_dois"]) for k, d in D.items() if d.get("supporting_dois")],
)
print("claim-only", len(D) - labels["all"]["semantic_triple"])
print(
    "sources with a claim-only record",
    len(pubs([k for k, d in D.items() if not triple(d)])),
)
print(
    "PMIDs without any triple",
    len(pubs(D) - pubs([k for k, d in D.items() if triple(d)])),
)
print("NCT00853580", sorted(trials["NCT00853580"]))
for k in ["C0009", "C17169", "C18012", "C18607"]:
    ids = links[triple(D[k])] if triple(D[k]) else [k]
    print(
        k, len(ids), len(pubs(ids)), sum(bool(re.search(prec, text(D[j]))) for j in ids)
    )
print("flags with a PMID that appears in another paper in the corpus")
seen = pubs(D)
ant = {
    k: {
        "PMID:" + m
        for m in re.findall(r"PMID:([0-9]+)", str(d.get("independence_flags")))
        if "PMID:" + m in seen and "PMID:" + m != d["source_pmid"]
    }
    for k, d in D.items()
}
print(
    sum(bool(v) for v in ant.values()),
    len({tuple(sorted([D[k]["source_pmid"], p])) for k in ant for p in ant[k]}),
)
print(
    "precision only markers in examples",
    [
        (k, bool(re.search(prec, text(D[k]))))
        for k in [
            "C0009",
            "C0150",
            "C17169",
            "C19682",
            "C19863",
            "C18607",
            "C18608",
            "C18012",
        ]
    ],
)
```
