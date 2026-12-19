"""Tests for scripts/check_claim_folders.py (claims/ folder invariants).

Run:  uv run --extra dev pytest tests/code -q
Fully self-contained: builds small synthetic claim trees in tmp_path, never reads claims/.
"""
import importlib.util
import json
import os
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_claim_folders", Path(__file__).parent.parent.parent / "scripts" / "check_claim_folders.py"
)
assert _SPEC is not None and _SPEC.loader is not None
ccf = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ccf)

TEXT = "Selumetinib reduces plexiform neurofibroma volume in children with NF1."


def pending(pid="a3f8c21b", **kw):
    c = {"claim_id": None, "pending_id": pid, "claim_text": TEXT, "source_pmid": "32187458",
         "status": "pending"}
    c.update(kw)
    return f"pending_{pid}.json", c


def rejected(rid="R0001", **kw):
    c = {"claim_id": rid, "pending_id": None, "claim_text": TEXT, "source_pmid": "32187458",
         "status": "rejected"}
    c.update(kw)
    return f"{rid}.json", c


def accepted(cid="C0001", **kw):
    c = {"claim_id": cid, "pending_id": None, "claim_text": TEXT, "source_pmid": "32187458",
         "status": "accepted"}
    c.update(kw)
    return f"{cid}.json", c


def secondary(pid="d4e5f6a7", **kw):
    c = {"claim_id": None, "pending_id": pid, "claim_text": TEXT, "source_pmid": "32187458",
         "status": "pending", "source_tier": "secondary", "cited_pmids": ["PMID:32187457"]}
    c.update(kw)
    return f"pending_{pid}.json", c


def build(tmp_path, pend=(), sec=(), acc=(), rej=()):
    for folder, items in (("pending", pend), ("secondary", sec), ("accepted", acc), ("rejected", rej)):
        d = tmp_path / folder
        d.mkdir(parents=True, exist_ok=True)
        for name, claim in items:
            (d / name).write_text(claim if isinstance(claim, str) else json.dumps(claim))
    return tmp_path


def other_text(n):
    return f"Distinct claim number {n} about neurofibromin function in Schwann cells."


def clean_tree(tmp_path):
    return build(tmp_path,
                 pend=[pending("aaaaaaaa", claim_text=other_text(1))],
                 acc=[accepted("C0001", claim_text=other_text(2))],
                 rej=[rejected("R0001", claim_text=other_text(3))])


def run(tree):
    return ccf.check(tree)[0]


# ---- a correct tree ------------------------------------------------------------------
def test_clean_tree_has_no_problems(tmp_path):
    assert run(clean_tree(tmp_path)) == {}


def test_empty_folders_are_fine(tmp_path):
    assert run(build(tmp_path)) == {}


def test_main_returns_0_and_prints_ok_summary_last(tmp_path, capsys):
    assert ccf.main(["--claims-dir", str(clean_tree(tmp_path))]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-1].startswith("claim folder check: OK") and "3 files" in out[-1]


# ---- pending/ ------------------------------------------------------------------------
@pytest.mark.parametrize("mutate, expect", [
    ({"status": "rejected"}, "status is 'rejected'"),
    ({"status": "accepted"}, "status is 'accepted'"),
    ({"status": None}, "status is None"),
    ({"pending_id": None}, "pending_id is not set"),
    ({"pending_id": ""}, "pending_id is not set"),
    ({"claim_id": "C0004"}, "claim_id is 'C0004'"),
    ({"claim_id": "R0001"}, "claim_id is 'R0001'"),
    ({"pending_id": "bbbbbbbb"}, "does not match the file name"),
    ({"source_tier": "secondary"}, "belong in claims/secondary/"),
])
def test_pending_violations(tmp_path, mutate, expect):
    name, c = pending("aaaaaaaa", **mutate)
    problems = run(build(tmp_path, pend=[(name, c)]))
    assert any(expect in m for m in problems[f"pending/{name}"]), problems


def test_secondary_folder_accepts_valid_secondary_and_rejects_primary(tmp_path):
    good = secondary("dddddddd", claim_text=other_text(10))
    assert run(build(tmp_path, sec=[good])) == {}
    bad = pending("eeeeeeee", claim_text=other_text(11), source_tier="primary")
    problems = run(build(tmp_path, sec=[bad]))
    assert any("must be 'secondary' in secondary/" in m for m in problems[f"secondary/{bad[0]}"]), problems


def test_pending_file_with_legacy_C_name_is_flagged(tmp_path):
    problems = run(build(tmp_path, pend=[("C0004.json", pending("aaaaaaaa")[1])]))
    assert any("file name must be pending_" in m for m in problems["pending/C0004.json"])


def test_the_real_legacy_c0004_shape_reports_all_four_defects(tmp_path):
    legacy = {"claim_id": "C0004", "pending_id": None, "status": "rejected",
              "claim_text": TEXT, "source_pmid": "2116237"}
    msgs = run(build(tmp_path, pend=[("C0004.json", legacy)]))["pending/C0004.json"]
    assert len(msgs) == 4, msgs


# ---- rejected/ and accepted/ ---------------------------------------------------------
@pytest.mark.parametrize("mutate, expect", [
    ({"status": "pending"}, "status is 'pending'"),
    ({"status": "accepted"}, "status is 'accepted'"),
    ({"claim_id": "R0002"}, "does not match the file name"),
    ({"pending_id": "aaaaaaaa"}, "pending_id is 'aaaaaaaa'"),
])
def test_rejected_violations(tmp_path, mutate, expect):
    name, c = rejected("R0001", **mutate)
    problems = run(build(tmp_path, rej=[(name, c)]))
    assert any(expect in m for m in problems[f"rejected/{name}"]), problems


def test_refuted_status_is_not_allowed_in_rejected(tmp_path):
    name, c = rejected("R0001", status="refuted")
    assert any("status is 'refuted'" in m for m in run(build(tmp_path, rej=[(name, c)]))[f"rejected/{name}"])


@pytest.mark.parametrize("status", ["pending", "under_verification", "verified"])
def test_a_pending_folder_claim_may_be_pending_under_verification_or_verified(tmp_path, status):
    name, c = pending("aaaaaaaa", status=status)
    assert run(build(tmp_path, pend=[(name, c)])) == {}


def test_rejected_file_named_like_an_accepted_claim_is_flagged(tmp_path):
    name, c = rejected("R0001")
    problems = run(build(tmp_path, rej=[("C0099.json", c)]))
    assert any("file name must be R####" in m for m in problems["rejected/C0099.json"])


@pytest.mark.parametrize("mutate, expect", [
    ({"status": "pending"}, "status is 'pending'"),
    ({"status": "rejected"}, "status is 'rejected'"),
    ({"claim_id": "C0002"}, "does not match the file name"),
    ({"pending_id": "aaaaaaaa"}, "pending_id is 'aaaaaaaa'"),
])
def test_accepted_violations(tmp_path, mutate, expect):
    name, c = accepted("C0001", **mutate)
    problems = run(build(tmp_path, acc=[(name, c)]))
    assert any(expect in m for m in problems[f"accepted/{name}"]), problems


def test_accepted_file_named_R_is_flagged(tmp_path):
    _, c = accepted("C0001")
    problems = run(build(tmp_path, acc=[("R0001.json", c)]))
    assert any("file name must be C####" in m for m in problems["accepted/R0001.json"])


@pytest.mark.parametrize("cid", ["C9999", "C10000", "C1234567"])
def test_accepted_accepts_four_or_more_digits(tmp_path, cid):
    assert run(build(tmp_path, acc=[accepted(cid)])) == {}


@pytest.mark.parametrize("rid", ["R9999", "R10000", "R1234567"])
def test_rejected_accepts_four_or_more_digits(tmp_path, rid):
    assert run(build(tmp_path, rej=[rejected(rid)])) == {}


@pytest.mark.parametrize("bad_cid", ["C001", "C999", "C12"])
def test_accepted_rejects_fewer_than_four_digits(tmp_path, bad_cid):
    problems = run(build(tmp_path, acc=[accepted(bad_cid)]))
    assert any("file name must be C####" in m for m in problems[f"accepted/{bad_cid}.json"]), problems


@pytest.mark.parametrize("bad_rid", ["R001", "R123", "R9"])
def test_rejected_rejects_fewer_than_four_digits(tmp_path, bad_rid):
    problems = run(build(tmp_path, rej=[rejected(bad_rid)]))
    assert any("file name must be R####" in m for m in problems[f"rejected/{bad_rid}.json"]), problems


def test_five_digit_C_name_in_rejected_is_still_flagged(tmp_path):
    problems = run(build(tmp_path, rej=[("C10000.json", rejected("C10000")[1])]))
    assert any("file name must be R####" in m for m in problems["rejected/C10000.json"]), problems


# ---- duplicates across folders -------------------------------------------------------
def test_pending_copy_of_a_rejected_claim_is_flagged_on_the_pending_side_only(tmp_path):
    pn, pc = pending("aaaaaaaa")
    rn, rc = rejected("R0001")
    problems = run(build(tmp_path, pend=[(pn, pc)], rej=[(rn, rc)]))
    assert list(problems) == [f"pending/{pn}"]
    assert "rejected/R0001.json" in problems[f"pending/{pn}"][0]


def test_pending_copy_of_an_accepted_claim_is_flagged(tmp_path):
    pn, pc = pending("aaaaaaaa")
    an, ac = accepted("C0001")
    assert list(run(build(tmp_path, pend=[(pn, pc)], acc=[(an, ac)]))) == [f"pending/{pn}"]


def test_accepted_and_rejected_twins_are_both_flagged(tmp_path):
    an, ac = accepted("C0001")
    rn, rc = rejected("R0001")
    assert set(run(build(tmp_path, acc=[(an, ac)], rej=[(rn, rc)]))) == {"accepted/C0001.json", "rejected/R0001.json"}


def test_one_pending_copy_in_three_folders_lists_both_other_locations(tmp_path):
    pn, pc = pending("aaaaaaaa")
    an, ac = accepted("C0001")
    rn, rc = rejected("R0001")
    msg = run(build(tmp_path, pend=[(pn, pc)], acc=[(an, ac)], rej=[(rn, rc)]))[f"pending/{pn}"][0]
    assert "accepted/C0001.json" in msg and "rejected/R0001.json" in msg


@pytest.mark.parametrize("variant", [
    TEXT.upper(), "  " + TEXT + "  ", TEXT.replace(" ", "  "), TEXT.rstrip("."), TEXT + "\n",
    TEXT.replace("Selumetinib", "selumetinib"),
])
def test_normalisation_catches_cosmetic_differences(tmp_path, variant):
    pn, pc = pending("aaaaaaaa", claim_text=variant)
    rn, rc = rejected("R0001")
    assert run(build(tmp_path, pend=[(pn, pc)], rej=[(rn, rc)])), variant


def test_unicode_compatibility_forms_are_normalised(tmp_path):
    pn, pc = pending("aaaaaaaa", claim_text="Selumetinib \uff52educes plexiform")   # fullwidth r
    rn, rc = rejected("R0001", claim_text="Selumetinib reduces plexiform")
    assert run(build(tmp_path, pend=[(pn, pc)], rej=[(rn, rc)]))


def test_same_text_from_a_different_paper_is_not_a_duplicate(tmp_path):
    pn, pc = pending("aaaaaaaa", source_pmid="11111111")
    rn, rc = rejected("R0001")
    assert run(build(tmp_path, pend=[(pn, pc)], rej=[(rn, rc)])) == {}


def test_different_text_from_the_same_paper_is_not_a_duplicate(tmp_path):
    pn, pc = pending("aaaaaaaa", claim_text=other_text(1))
    rn, rc = rejected("R0001")
    assert run(build(tmp_path, pend=[(pn, pc)], rej=[(rn, rc)])) == {}


def test_doi_only_claims_are_compared_on_doi(tmp_path):
    pc = {"claim_id": None, "pending_id": "aaaaaaaa", "claim_text": TEXT, "source_doi": "10.1/X", "status": "pending"}
    rc = {"claim_id": "R0001", "pending_id": None, "claim_text": TEXT, "source_doi": "10.1/x", "status": "rejected"}
    assert run(build(tmp_path, pend=[("pending_aaaaaaaa.json", pc)], rej=[("R0001.json", rc)]))


def test_claims_without_a_source_are_never_matched(tmp_path):
    pc = {"claim_id": None, "pending_id": "aaaaaaaa", "claim_text": TEXT, "status": "pending"}
    rc = {"claim_id": "R0001", "pending_id": None, "claim_text": TEXT, "status": "rejected"}
    assert run(build(tmp_path, pend=[("pending_aaaaaaaa.json", pc)], rej=[("R0001.json", rc)])) == {}


def test_duplicates_inside_one_folder_are_not_this_checks_business(tmp_path):
    a, b = pending("aaaaaaaa"), pending("bbbbbbbb")
    assert run(build(tmp_path, pend=[a, b])) == {}


# ---- bad files and bad trees ---------------------------------------------------------
def test_unparseable_json_is_reported_not_raised(tmp_path):
    problems = run(build(tmp_path, pend=[("pending_aaaaaaaa.json", "{not json")]))
    assert "cannot parse JSON" in problems["pending/pending_aaaaaaaa.json"][0]


def test_non_object_json_is_reported(tmp_path):
    problems = run(build(tmp_path, pend=[("pending_aaaaaaaa.json", "[1, 2]")]))
    assert "not a JSON object" in problems["pending/pending_aaaaaaaa.json"][0]


def test_non_json_files_such_as_gitkeep_are_ignored(tmp_path):
    t = clean_tree(tmp_path)
    (t / "pending" / ".gitkeep").write_text("")
    (t / "pending" / "notes.txt").write_text("hi")
    assert run(t) == {}


def test_missing_folder_exits_2_with_a_summary_line(tmp_path, capsys):
    (tmp_path / "pending").mkdir()
    assert ccf.main(["--claims-dir", str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert "does not exist" in captured.err
    assert captured.out.strip().splitlines()[-1].startswith("claim folder check:")


# ---- reporting -----------------------------------------------------------------------
def test_failure_exit_code_and_last_line_summary(tmp_path, capsys):
    pn, pc = pending("aaaaaaaa")
    rn, rc = rejected("R0001")
    cn, cc = pending("bbbbbbbb", claim_text=other_text(9), status="rejected")
    t = build(tmp_path, pend=[(pn, pc), (cn, cc)], rej=[(rn, rc)])
    assert ccf.main(["--claims-dir", str(t)]) == 1
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("claim folder check: FAILED, 2 of 3 files")
    assert "1 duplicate" in last and "1 with wrong status" in last


def test_default_claims_dir_is_the_repo_claims_folder():
    assert ccf.REPO_ROOT.joinpath("claims", "pending").is_dir()


# ---- the closed allowlist of legacy C#### ids in rejected/ ----------------------------
LEGACY = ("C0004", "C0005", "C0012")


def legacy_rejected(cid, **kw):
    return rejected(cid, **kw)          # same shape: claim_id == file name, status rejected


def test_the_allowlist_is_exactly_the_three_legacy_ids():
    assert set(ccf.LEGACY_REJECTED_IDS) == set(LEGACY)
    assert all(reason.strip() for reason in ccf.LEGACY_REJECTED_IDS.values())


@pytest.mark.parametrize("cid", LEGACY)
def test_each_legacy_id_is_accepted_in_rejected(tmp_path, cid):
    name, c = legacy_rejected(cid, claim_text=other_text(7))
    assert run(build(tmp_path, rej=[(name, c)])) == {}


def test_all_three_legacy_ids_together_pass(tmp_path):
    rej = [legacy_rejected(cid, claim_text=other_text(i)) for i, cid in enumerate(LEGACY)]
    assert run(build(tmp_path, rej=rej)) == {}


@pytest.mark.parametrize("cid", ["C0001", "C0006", "C0011", "C0013", "C0099", "C9999"])
def test_a_fourth_C_id_in_rejected_still_fails(tmp_path, cid):
    name, c = legacy_rejected(cid)
    problems = run(build(tmp_path, rej=[(name, c)]))
    assert any("file name must be R####" in m for m in problems[f"rejected/{name}"]), problems


def test_the_allowlist_is_not_a_pattern_neighbouring_ids_fail(tmp_path):
    for cid in ("C0003", "C0006", "C0013", "C0104"):
        name, c = legacy_rejected(cid, claim_text=other_text(hash(cid) % 1000))
        assert run(build(tmp_path / cid, rej=[(name, c)])), cid


def test_an_allowlisted_name_still_needs_a_matching_claim_id(tmp_path):
    name, c = legacy_rejected("C0004", claim_id="C0099")
    problems = run(build(tmp_path, rej=[(name, c)]))
    assert any("does not match the file name" in m for m in problems["rejected/C0004.json"])


def test_an_allowlisted_file_must_still_have_rejected_status_and_no_pending_id(tmp_path):
    name, c = legacy_rejected("C0005", status="pending", pending_id="aaaaaaaa")
    msgs = run(build(tmp_path, rej=[(name, c)]))["rejected/C0005.json"]
    assert any("status is 'pending'" in m for m in msgs) and any("pending_id is" in m for m in msgs)


def test_the_allowlist_applies_only_to_rejected(tmp_path):
    name, c = accepted("C0004", status="accepted")
    assert run(build(tmp_path, acc=[(name, c)])) == {}                        # C0004 is a valid accepted name anyway
    name, c = pending("aaaaaaaa")
    problems = run(build(tmp_path, pend=[("C0004.json", c)]))
    assert any("file name must be pending_" in m for m in problems["pending/C0004.json"])


def test_a_legacy_file_is_still_compared_for_cross_folder_duplicates(tmp_path):
    ln, lc = legacy_rejected("C0005")
    pn, pc = pending("aaaaaaaa")
    problems = run(build(tmp_path, pend=[(pn, pc)], rej=[(ln, lc)]))
    assert list(problems) == [f"pending/{pn}"]


# ---- unreadable input must never look like an empty, passing folder -----------------------
needs_perms = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")


@needs_perms
def test_an_unlistable_folder_is_exit_2_not_ok(tmp_path, capsys):
    t = clean_tree(tmp_path)
    (t / "rejected").chmod(0o000)
    try:
        assert ccf.main(["--claims-dir", str(t)]) == 2
    finally:
        (t / "rejected").chmod(0o755)
    captured = capsys.readouterr()
    assert "Permission" in captured.err
    assert captured.out.strip().splitlines()[-1] == "claim folder check: could not run"


@needs_perms
def test_an_unreadable_claim_file_is_exit_2_not_skipped(tmp_path):
    t = clean_tree(tmp_path)
    victim = next((t / "rejected").glob("*.json"))
    victim.chmod(0o000)
    try:
        assert ccf.main(["--claims-dir", str(t)]) == 2
    finally:
        victim.chmod(0o644)


def test_an_empty_but_readable_folder_is_still_valid(tmp_path):
    assert ccf.main(["--claims-dir", str(build(tmp_path))]) == 0


# ---- explicit UTF-8 ---------------------------------------------------------------------
CAFE = "The café assay measured neurofibromin activity in Schwann cells."


def test_literal_and_escaped_unicode_are_the_same_claim(tmp_path):
    """build() writes json.dumps output, which escapes non-ASCII; write the literal form raw."""
    pn, pc = pending("aaaaaaaa", claim_text=CAFE)
    rn, rc = rejected("R0001", claim_text=CAFE)
    t = build(tmp_path, rej=[(rn, rc)])
    (t / "pending").mkdir(exist_ok=True)
    (t / "pending" / pn).write_bytes(json.dumps(pc, ensure_ascii=False).encode("utf-8"))   # literal é
    assert b"caf\xc3\xa9" in (t / "pending" / pn).read_bytes()
    assert b"\\u00e9" in (t / "rejected" / rn).read_bytes()                                 # escaped é
    assert list(run(t)) == [f"pending/{pn}"]


def test_utf8_files_are_read_correctly_even_under_a_non_utf8_locale(tmp_path):
    """The default encoding comes from the locale; with a non-UTF-8 one read_text() would fail."""
    import subprocess, sys
    pn, pc = pending("aaaaaaaa", claim_text=CAFE)
    rn, rc = rejected("R0001", claim_text=CAFE)
    t = build(tmp_path, rej=[(rn, rc)])
    (t / "pending").mkdir(exist_ok=True)
    (t / "pending" / pn).write_bytes(json.dumps(pc, ensure_ascii=False).encode("utf-8"))
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "LANG", "LC_ALL", "LC_CTYPE")}
    env.update({"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "PYTHONDONTWRITEBYTECODE": "1"})
    p = subprocess.run([sys.executable, str(Path(ccf.__file__)), "--claims-dir", str(t)],
                       capture_output=True, text=True, env=env)
    assert "cannot parse JSON" not in p.stdout, p.stdout
    assert "same claim" in p.stdout and p.returncode == 1, p.stdout + p.stderr
