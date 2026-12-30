"""Offline tests for the shorts/ monorepo port and native assertions/ reader."""
import importlib
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
SHORTS = REPO / "shorts"


def _import_shorts(name: str):
    if str(SHORTS) not in sys.path:
        sys.path.insert(0, str(SHORTS))
    mod = importlib.import_module(name)
    return importlib.reload(mod)


def test_shorts_layout_has_editorial_brief_and_no_agents_md():
    assert (SHORTS / "EDITORIAL_BRIEF.md").is_file()
    assert not (SHORTS / "AGENTS.md").exists()
    cli = SHORTS / "nf1-short"
    assert cli.is_file() and os.access(cli, os.X_OK)


def test_story_paths_auto_detect_repo_and_respect_env(tmp_path):
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("NF1_SHORTS_HOME", None)
        os.environ.pop("NF1_ORACLE_HOME", None)
        story = _import_shorts("story")
        assert story.ROOT == SHORTS
        assert story.REPO == REPO
        assert story.DATA_HOME == SHORTS / "workspace"

    with patch.dict(os.environ, {"NF1_SHORTS_HOME": str(tmp_path)}, clear=False):
        story = _import_shorts("story")
        assert story.DATA_HOME == tmp_path


def test_evidence_lookup_reads_native_accepted_assertion_by_question_and_id():
    _import_shorts("story")
    evidence = _import_shorts("evidence")

    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("ORACLE_ASSERTIONS", None)

        by_id = evidence.lookup("A0001")
        assert "A0001" in by_id
        a1 = by_id["A0001"]
        assert a1["status"] == "accepted"
        assert a1["verdict"] == "supported"
        assert len(a1["claims"]) >= 2
        assert "C0013" in a1["claims"]
        assert len(a1["revision"]) == 40

        by_q = evidence.lookup(a1["questions"][0])
        assert list(by_q.keys()) == ["A0001"]

        # Non-matching question returns empty dict (falls back to claim search)
        assert evidence.lookup("Completely unrelated nonexistent NF1 query xyzzy") == {}


def test_evidence_lookup_examples_still_works():
    _import_shorts("story")
    evidence = _import_shorts("evidence")
    ex = evidence.lookup("How can NF1 affect learning?", examples=True)
    assert "local-learning" in ex
    assert ex["local-learning"]["status"] == "provisional"


def test_nf1_short_cli_help():
    res = subprocess.run(
        [sys.executable, str(SHORTS / "shorts.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    assert "--preview" in res.stdout
    assert "--draft" in res.stdout


def test_manifest_sync_and_staleness(tmp_path):
    manifest = _import_shorts("manifest")
    csv_path = tmp_path / "manifest.csv"
    rows, counts = manifest.sync_manifest(REPO, csv_path, write=True)
    assert counts["total"] >= 30
    assert counts["added"] == counts["total"]
    assert csv_path.is_file()
    # A0001 (supported) is included; insufficient assertions are excluded
    by_id = {r["assertion_id"]: r for r in rows}
    assert "A0001" in by_id and by_id["A0001"]["status"] == "queued"
    assert all(r["verdict"] != "insufficient" for r in rows)

    # Update row to draft and verify second sync preserves status
    updated = manifest.update_row(
        "A0001",
        status="draft",
        story_path="shorts/stories/A0001.json",
        manifest_path=csv_path,
    )
    assert updated["status"] == "draft"
    rows2, counts2 = manifest.sync_manifest(REPO, csv_path, write=True)
    assert counts2["added"] == 0
    assert {r["assertion_id"]: r for r in rows2}["A0001"]["status"] == "draft"


def test_graphic_agent_validates_and_renders_offline(tmp_path):
    ga = _import_shorts("graphic_agent")
    spec = {
        "name": "placebo_bars",
        "theme": "iris",
        "description": "Two bars comparing treatment and placebo pain change.",
        "shapes": [
            {"type": "rounded_rect", "x0": 0.2, "y0": 0.25, "x1": 0.42, "y1": 0.85, "stroke": "accent", "fill": "accent", "width": 3},
            {"type": "rounded_rect", "x0": 0.58, "y0": 0.45, "x1": 0.8, "y1": 0.85, "stroke": "muted", "fill": "secondary", "width": 3},
            {"type": "line", "x0": 0.12, "y0": 0.85, "x1": 0.88, "y1": 0.85, "stroke": "ink", "width": 4},
        ],
    }
    assert ga.validate_spec(spec)["name"] == "placebo_bars"

    # Reject unsupported shape types and out-of-range coordinates
    bad = dict(spec, shapes=[{"type": "eval", "x0": 0.1, "y0": 0.1, "x1": 0.2, "y1": 0.2}])
    try:
        ga.validate_spec(bad)
        raise AssertionError("Expected ValueError for unsupported shape type")
    except ValueError:
        pass

    import pytest
    pytest.importorskip("PIL", reason="pillow is an optional --extra shorts dependency")
    out_png = tmp_path / "bars.png"
    ga.render_spec(spec, out_png, size=256)
    assert out_png.is_file() and out_png.stat().st_size > 500


def test_story_jargon_guard_rejects_raw_pv_and_undefined_mpnst():
    story = _import_shorts("story")
    cut_pv = {
        "scenes": [
            {"title": "Test", "copy": "1 in 1286 had an NF1 PV.", "voice": "1 in 1286 had an NF1 PV."},
            {"title": "End", "copy": "Testing changes measured rates.", "voice": "Testing changes measured rates."},
        ]
    }
    try:
        story.check_language(cut_pv)
        raise AssertionError("Expected ValueError for raw PV acronym")
    except ValueError as exc:
        assert "PV" in str(exc)

    cut_mpnst_undef = {
        "scenes": [
            {"title": "Test", "copy": "4% developed MPNST.", "voice": "4% developed MPNST."},
            {"title": "End", "copy": "Earlier onset changes monitoring.", "voice": "Earlier onset changes monitoring."},
        ]
    }
    try:
        story.check_language(cut_mpnst_undef)
        raise AssertionError("Expected ValueError for undefined MPNST")
    except ValueError as exc:
        assert "mpnst" in str(exc).lower()

    cut_mpnst_ok = {
        "scenes": [
            {"title": "Test", "copy": "4% developed an MPNST, a nerve cancer.", "voice": "4% developed an MPNST, a nerve cancer."},
            {"title": "End", "copy": "Earlier onset distinguishes NF1 cases.", "voice": "Earlier onset distinguishes NF1 cases."},
        ]
    }
    story.check_language(cut_mpnst_ok)

    # Reject missing article ("had MPNST") and number overload (>3 numbers in one scene)
    cut_article = {
        "scenes": [
            {"title": "Test", "copy": "4% had MPNST, a nerve cancer.", "voice": "4% had MPNST, a nerve cancer."},
            {"title": "End", "copy": "Earlier onset distinguishes NF1 cases.", "voice": "Earlier onset distinguishes NF1 cases."},
        ]
    }
    try:
        story.check_language(cut_article)
        raise AssertionError("Expected ValueError for 'had MPNST'")
    except ValueError as exc:
        assert "an MPNST" in str(exc)

    cut_nums = {
        "scenes": [
            {"title": "Test", "copy": "1, 2, 3, and 4 numbers in one line.", "voice": "1, 2, 3, and 4 numbers in one line."},
            {"title": "End", "copy": "Keep Shorts focused on one takeaway.", "voice": "Keep Shorts focused on one takeaway."},
        ]
    }
    try:
        story.check_language(cut_nums)
        raise AssertionError("Expected ValueError for >3 numbers in one scene")
    except ValueError as exc:
        assert "too many numbers" in str(exc)

    # Existing approved stories must all still pass check_language()
    import json
    ep = json.loads((SHORTS / "episode.json").read_text())
    for cut in ep["cuts"].values():
        story.check_language(cut)
    for fp in sorted((SHORTS / "stories").glob("*.json")):
        story.check_language(json.loads(fp.read_text()))


def test_editorial_review_validation_and_claim_loading():
    ed = _import_shorts("editorial_review")
    claims = ed.load_cited_claims({"scenes": [{"support": ["C7359", "C18572"]}]})
    assert "C7359" in claims and "C18572" in claims
    assert claims["C18572"]["source_pmid"] == "PMID:42387549"

    ok = ed.validate_editorial_result({
        "decision": "approve",
        "answers_question": True,
        "has_so_what": True,
        "warm_and_accessible": True,
        "evidence_faithful": True,
        "summary": "Clear answer and strong takeaway.",
        "edits": [],
    })
    assert ok["decision"] == "approve"

    # Inconsistent approve with a False criterion is downgraded to revise
    downgraded = ed.validate_editorial_result({
        "decision": "approve",
        "answers_question": False,
        "has_so_what": True,
        "warm_and_accessible": True,
        "evidence_faithful": True,
        "summary": "Never answered why.",
        "edits": ["Explain why in Scene 2."],
    })
    assert downgraded["decision"] == "revise"


def test_private_upload_metadata_sets_ai_disclosure_and_content_fields(tmp_path):
    pu = _import_shorts("private_upload")
    body = pu.metadata("How common is NF1?", "Evidence-backed NF1 summary.")
    assert body["snippet"]["categoryId"] == "27"
    assert body["snippet"]["defaultLanguage"] == "en"
    assert body["snippet"]["defaultAudioLanguage"] == "en"
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["containsSyntheticMedia"] is True
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert body["status"]["embeddable"] is True
    assert body["status"]["publicStatsViewable"] is True
    assert body["status"]["license"] == "youtube"

    # Non-private or scheduled uploads must still be rejected
    bad = {"status": {"privacyStatus": "public"}}
    try:
        pu.deliver(None, "UC123", tmp_path / "v.mp4", bad, tmp_path / "upload.json")
        raise AssertionError("Expected ValueError for public upload")
    except ValueError as exc:
        assert "private" in str(exc).lower()
