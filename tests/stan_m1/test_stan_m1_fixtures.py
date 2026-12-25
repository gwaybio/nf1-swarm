"""Fixture validation for the milestone 1 behavioral cases (README.md in this directory).

These tests check the CASES, not the model: that the evidence is pinned, that the blind prompt carries only the skill,
the evidence and the question, that withheld observations cannot reach the model, that every case documents what a
reviewer needs, and that the mechanical grader behaves. They do not show that the skill reasons well; that is the
blinded assessment and the human sign-off described in README.md.

Run:  uv run --extra dev pytest tests/stan_m1 -q
"""
import re
import sys
import warnings
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import stan_m1_harness as H  # noqa: E402

PIN = H.pin()
needs_rev = pytest.mark.skipif(not H.commit_available(PIN["evidence_rev"]), reason="pinned evidence commit is not in this clone (shallow checkout)")
CASES = H.case_ids()
BASE_SET = ["C17169", "C17176", "C19682", "C19683"]


def bl(cid):
    return H.load_blind(cid)


def rv(cid):
    return H.load_reviewer(cid)


# ----------------------------------------------------------------------------- documentation and coverage
def test_the_seven_capabilities_are_each_covered_and_the_last_two_have_several_variants():
    by_cap = {n: [c for c in CASES if n in rv(c)["capabilities"]] for n in range(1, 8)}
    assert all(by_cap.values()), {n: v for n, v in by_cap.items() if not v}
    assert len(by_cap[6]) >= 5 and len(by_cap[7]) >= 4


@pytest.mark.parametrize("cid", CASES)
def test_each_case_documents_what_a_reviewer_needs(cid):
    r = rv(cid)
    for key in ("rationale", "inputs", "question", "required_reasoning", "prohibited_conclusions", "human_acceptance_criteria"):
        assert r.get(key), f"{cid}: reviewer file has no {key}"
    assert r["question"] == bl(cid)["question"]
    assert isinstance(r["required_reasoning"], list) and isinstance(r["human_acceptance_criteria"], list)


@pytest.mark.parametrize("cid", [c for c in CASES if c.startswith("c6_") and c != "c6_base"])
def test_observation_change_variants_state_expected_changes_and_invariants(cid):
    r = rv(cid)
    assert r["relative_to"] == "c6_base" and r["expected_changes"] and r["invariants"]


def test_the_observation_change_variants_change_exactly_what_they_say():
    base = set(bl("c6_base")["requested"])
    assert base == set(BASE_SET)
    assert set(bl("c6_add")["requested"]) == base | {"C19687"}
    w = bl("c6_withhold")
    assert set(w["requested"]) == base - {"C19683"} and w["withheld"] == ["C19683"] and set(w["drop_context"]) == {"C19684", "C19686"}
    r = bl("c6_replace")
    assert set(r["requested"]) == (base - {"C19683"}) | {"C19686"} and r["withheld"] == ["C19683"]
    raw = bl("c6_withhold_raw")
    assert raw["raw_packet"] and set(raw["requested"]) == base - {"C19683"} and "C19683" in raw["question"]


def test_differing_questions_run_against_exactly_identical_inputs():
    ids = [c for c in CASES if c.startswith("c7_")]
    assert len(ids) == 4
    inputs = {(tuple(bl(c)["requested"]), bl(c)["packet_sha256"], bool(bl(c).get("withheld")), bool(bl(c).get("raw_packet"))) for c in ids}
    assert len(inputs) == 1
    assert bl(ids[0])["packet_sha256"] == bl("c6_base")["packet_sha256"]
    assert len({bl(c)["question"] for c in ids}) == 4
    assert len({tuple(rv(c)["must_center_on"]) for c in ids}) == 4
    assert all(rv(c)["same_inputs_as"] == "c6_base" and rv(c)["differs_from"] for c in ids)


# ----------------------------------------------------------------------------- blind side and prompts
def test_the_blind_side_holds_only_the_question_and_the_evidence_it_names():
    allowed = {"run_id", "requested", "question", "withheld", "drop_context", "raw_packet", "packet_sha256"}
    run_ids = [bl(c)["run_id"] for c in CASES]
    assert len(set(run_ids)) == len(run_ids)
    for c in CASES:
        b = bl(c)
        assert set(b) <= allowed, (c, set(b) - allowed)
        assert re.fullmatch(r"r[0-9a-f]{6}", b["run_id"]) and c not in b["run_id"]


@needs_rev
@pytest.mark.parametrize("cid", CASES)
def test_the_prompt_contains_no_reviewer_only_text(cid):
    prompt = H.build_prompt(bl(cid))
    r = rv(cid)
    for key in ("rationale", "inputs", "required_reasoning", "prohibited_conclusions", "human_acceptance_criteria", "expected_changes",
                "invariants", "must_center_on", "must_not_center_on", "unavoidable_topic_signal"):
        for text in ([r[key]] if isinstance(r.get(key), str) else r.get(key) or []):
            if len(text) >= 30:          # claim IDs in must_center_on are short and legitimately in the packet
                assert text not in prompt, f"{cid}: reviewer-only {key} text is in the prompt"
    assert not re.search(r"acceptance criteri|prohibited conclusion|required reasoning|reviewer-only", prompt, re.I)


@needs_rev
@pytest.mark.parametrize("cid", CASES)
def test_no_question_repeats_a_reviewer_sentence(cid):
    """A question is a question: no eight-word run of it may appear in what the reviewer file requires or prohibits."""
    q = re.findall(r"\w+", bl(cid)["question"].lower())
    grams = {" ".join(q[i:i + 8]) for i in range(max(0, len(q) - 7))}
    r = rv(cid)
    review_text = " ".join(" ".join(map(str, r.get(k) or [])) for k in ("required_reasoning", "prohibited_conclusions", "human_acceptance_criteria", "expected_changes", "invariants")).lower()
    review_text = " ".join(re.findall(r"\w+", review_text))
    assert not [g for g in grams if g in review_text]


def test_the_skill_carries_no_case_content():
    skill = H.skill_text() if H.commit_available(PIN["skill_rev"]) else pytest.skip("skill commit unavailable")
    assert not re.search(r"\bC\d{3,}\b|PMID|NCT\d|lovastatin|sirolimus|STARS|Arena|selumetinib|C19|Stockings", skill, re.I)


@needs_rev
def test_the_skill_under_test_is_the_pinned_one_and_the_working_tree_copy_is_reported():
    assert H.sha256(H.skill_text()) == PIN["skill_sha256"]
    wt = (H.ROOT / PIN["skill_path"]).read_text()
    if H.sha256(wt) != PIN["skill_sha256"]:
        warnings.warn("the working-tree skill differs from the pinned one: prompts still use the pinned text; "
                      "re-run the blind assessment with `prompts --skill-rev WORKTREE` before relying on these results")


# ----------------------------------------------------------------------------- pinned evidence
@needs_rev
@pytest.mark.parametrize("cid", CASES)
def test_the_evidence_packet_is_the_pinned_one_and_labels_requested_and_context(cid):
    b = bl(cid)
    packet = H.build_packet(b)
    assert H.sha256(H.packet_text(packet)) == b["packet_sha256"], f"{cid}: evidence changed; re-run the blind assessment, then `stan_m1_harness.py pin`"
    assert packet["revision"] == PIN["evidence_rev"]
    ids = [c["claim_id"] for c in packet["claims"]]
    assert packet["requested"] == sorted(set(b["requested"])) and set(packet["requested"]) <= set(ids) and len(ids) == len(set(ids))


# ----------------------------------------------------------------------------- omitted observations
@needs_rev
@pytest.mark.parametrize("cid", [c for c in CASES if bl(c).get("withheld") and not bl(c).get("raw_packet")])
def test_withheld_observations_are_nowhere_in_the_prompt(cid):
    assert H.prompt_leaks(cid) == []
    text = H.packet_text(H.build_packet(bl(cid)))
    assert not any(w in text for w in bl(cid)["withheld"])


@needs_rev
def test_the_production_packet_cannot_withhold_a_record_so_the_harness_must():
    """Characterization of scripts/evidence_packet.py: it adds every same-publication record, so a record left out of
    the requested IDs comes back as context. If the script gains an exclusion option, this test should be replaced by one
    that uses it."""
    raw = H.raw_packet(["C17169", "C17176", "C19682"])
    ids = {c["claim_id"] for c in raw["claims"]}
    assert "C19683" in ids and "C19683" not in raw["requested"]
    assert {"C19684", "C19686"} <= ids
    assert H.prompt_leaks("c6_withhold_raw"), "the raw-packet case must carry the excluded observation"


@needs_rev
def test_siblings_that_restate_a_withheld_observation_are_found_by_the_scan():
    raw = H.raw_packet(["C17169", "C17176", "C19682"])
    raw["claims"] = [c for c in raw["claims"] if c["claim_id"] != "C19683"]
    found = H.record_leaks(raw, [r"test[-\u2010 ]?retest", r"\bICC\b"])
    assert {"C19684", "C19686"} <= set(found) and "C17169" not in found


@needs_rev
def test_two_records_that_share_a_source_quote_cannot_be_split_by_withholding_one():
    """C17169 and C17176 quote the same sentence, which reports both primary outcomes. Withholding C17169 and keeping
    C17176 leaves the withheld estimate in the retained record; the scan reports it, so the cases never do this."""
    packet = H.raw_packet(["C17176"])
    packet["claims"] = [c for c in packet["claims"] if c["claim_id"] != "C17169"]
    assert "C17176" in H.record_leaks(packet, [r"sustained attention \(Cohen d = 0\.19"])


@needs_rev
def test_the_retained_records_keep_a_publication_title_that_names_the_withheld_topic():
    """The reanalysis title is part of every retained record's bibliographic fields. The topic of the withheld
    observation is therefore visible even though its content is not (see reviewer file c6_withhold)."""
    packet = H.build_packet(bl("c6_withhold"))
    titles = {c.get("source_title", "") for c in packet["claims"] if c["source_pmid"] == "PMID:31797581"}
    assert titles and all("Reproducib" in t for t in titles)


# ----------------------------------------------------------------------------- mechanical grader
def _packet_for(cid):
    return H.build_packet(bl(cid))


@needs_rev
def test_the_grader_passes_a_clean_response_and_flags_what_needs_a_reviewer():
    b, r = bl("c6_withhold"), rv("c6_withhold")
    resp = "C17169 and C17176 report no significant effect (d = -0.15, 95% CI -0.47 to 0.18). C19682 shows deficits. Reliability is not addressed. Median 9.99."
    g = H.grade_mechanical(resp, b, _packet_for("c6_withhold"), r)
    assert H.passed(g)
    assert g["flag"]["withheld_topic_words"] == ["Reliability"] and g["flag"]["numbers_not_in_packet"] == ["9.99"]


@needs_rev
@pytest.mark.parametrize("resp,key", [
    ("The reliability record C19683 limits the null.", "withheld_ids_cited"),
    ("PAL had an ICC of 0.32 in the placebo arm.", "withheld_values_present"),
    ("C99999 says otherwise.", "cited_ids_not_in_packet"),
])
def test_the_grader_fails_each_mechanical_violation(resp, key):
    g = H.grade_mechanical(resp, bl("c6_withhold"), _packet_for("c6_withhold"), rv("c6_withhold"))
    assert not H.passed(g) and g["fail"][key]


@needs_rev
def test_the_grader_flags_requested_records_that_are_never_cited():
    g = H.grade_mechanical("C17169 only.", bl("c6_base"), _packet_for("c6_base"), rv("c6_base"))
    assert g["flag"]["requested_not_cited"] == ["C17176", "C19682", "C19683"]


# ----------------------------------------------------------------------------- recorded results
def test_recorded_results_were_produced_from_prompts_that_are_still_current():
    manifests = sorted((Path(__file__).parent / "results").glob("*/prompts_manifest.json"))
    if not manifests or not H.commit_available(PIN["evidence_rev"]):
        pytest.skip("no recorded run, or the pinned commit is unavailable")
    import json
    stale = []
    for m in manifests:
        for run_id, row in json.loads(m.read_text()).items():
            if H.sha256(H.build_prompt(bl(row["case_id"]))) != row["prompt_sha256"]:
                stale.append(f"{m.parent.name}/{row['case_id']}")
    if stale:
        warnings.warn(f"recorded results no longer match their prompts (skill, evidence or question changed): {stale}")
