"""End to end on a temporary git repository (offline, no model): build, validate, fake harness result, attach, summarise.
The last test runs the same routes on the real pinned revision and is skipped where that commit is not available."""
import json
import subprocess

import pytest
from fixtures import build_records, git_repo
import cli
from corpus import REPO_ROOT, Corpus, load_accepted
from contract import errors, validate_input

REAL = "b7ad940827e080a7fedfa993f6aaac5bf79fe4b9"


def run(*argv):
    return cli.main(list(argv))


def test_pipeline(tmp_path, capsys):
    repo, out = tmp_path / "repo", tmp_path / "scratch"
    rev = git_repo(repo, build_records())
    assert run("build-input", "--revision", rev, "--repo", str(repo), "--seed", "C1", "--question", "Do the responses last?",
               "--out", str(out), "--order-seed", "3", "--stratum", "clinical", "--sampling-seed", "9") == 0
    manifest = [json.loads(line) for line in (out / "manifest.jsonl").read_text().splitlines()]
    assert sorted(m["route"] for m in manifest) == ["entities", "paths", "source_study", "text"]
    positions = {json.loads(p.read_text())["provenance"]["arm_order"]["position"] for p in (out / "inputs").glob("*.json")}
    assert positions == {1, 2, 3, 4}
    files = sorted((out / "inputs").glob("*.json"))
    assert run("validate-input", *map(str, files), "--revision", rev, "--repo", str(repo)) == 0
    doc = json.loads(files[0].read_text())
    assert set(doc["packet"]) == {"revision", "requested", "claims"}       # the model-facing part carries no arm label
    assert "route" not in json.dumps(doc["packet"]) and "route" in doc["provenance"]
    res = {"run_id": doc["run_id"], "error": None,
           "output": {"candidates": [{"statement": "s", "scope": "c", "justification": "j", "limitations": [],
                                      "evidence": [{"claim_id": c, "role": "supports", "contribution": "x"} for c in doc["packet"]["requested"][:2]]}],
                      "abstention_reason": None},
           "metrics": {"model": None, "reasoning_effort": None, "input_tokens": None, "output_tokens": None, "cached_tokens": None,
                       "reasoning_tokens": None, "elapsed_seconds": 2.0, "cost_usd": None}}
    (tmp_path / "result.json").write_text(json.dumps(res))
    assert run("validate-result", "--input", str(files[0]), "--result", str(tmp_path / "result.json")) == 0
    assert run("attach", "--input", str(files[0]), "--result", str(tmp_path / "result.json"),
               "--retrieval", str(out / "retrieval" / files[0].name), "--harness-revision", "abc", "--out", str(out / "records")) == 0
    capsys.readouterr()
    assert run("summarize", str(out / "records")) == 0
    assert "ALL PRIMARY" in capsys.readouterr().out


def test_artifacts_are_refused_inside_the_repository(tmp_path):
    repo = tmp_path / "repo"
    rev = git_repo(repo, build_records())
    with pytest.raises(SystemExit):
        run("build-input", "--revision", rev, "--repo", str(repo), "--seed", "C1", "--question", "q", "--out", str(REPO_ROOT / "experiments" / "stan_pilot" / "x"))
    with pytest.raises(SystemExit):
        run("attach", "--input", "a", "--result", "b", "--out", str(REPO_ROOT / "scratch"))


def test_a_bad_result_exits_nonzero(tmp_path):
    repo, out = tmp_path / "repo", tmp_path / "scratch"
    rev = git_repo(repo, build_records())
    run("build-input", "--revision", rev, "--repo", str(repo), "--seed", "C1", "--question", "q", "--routes", "entities", "--out", str(out))
    f = next((out / "inputs").glob("*.json"))
    doc = json.loads(f.read_text())
    bad = {"run_id": doc["run_id"], "output": None, "error": "timeout",
           "metrics": {k: None for k in ("model", "reasoning_effort", "input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens", "elapsed_seconds", "cost_usd")}}
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    assert run("validate-result", "--input", str(f), "--result", str(tmp_path / "bad.json")) == 0      # a transport failure is a class, not an input error
    bad["output"] = {"candidates": []}
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    assert run("validate-result", "--input", str(f), "--result", str(tmp_path / "bad.json")) == 1


def _real_available():
    return subprocess.run(["git", "cat-file", "-e", f"{REAL}^{{commit}}"], cwd=REPO_ROOT, capture_output=True).returncode == 0


@pytest.mark.skipif(not _real_available(), reason="pinned evidence commit not in this clone")
def test_real_revision_counts_routes_and_determinism():
    commit, records = load_accepted(REAL)
    corpus = Corpus(commit, records)
    assert corpus.n == 22365 and sum(1 for r in records.values() if not r.get("semantic_triple")) == 19638
    from packet import build_input
    from routes import ROUTES
    seen = {}
    for name in ROUTES:
        doc, retrieval = build_input(corpus, "C5766", "Do selumetinib responses last in children with plexiform neurofibromas?", name, "runreal01",
                                     max_input_tokens=40000)
        assert errors(validate_input(doc, corpus)) == [] and len(doc["packet"]["requested"]) <= 12
        again, _ = build_input(corpus, "C5766", "Do selumetinib responses last in children with plexiform neurofibromas?", name, "runreal01",
                               max_input_tokens=40000)
        assert again["provenance"]["packet_sha256"] == doc["provenance"]["packet_sha256"]
        seen[name] = set(doc["packet"]["requested"])
    assert all("C5766" in s for s in seen.values())
    assert len({frozenset(s) for s in seen.values()}) == 4          # the four arms nominate different packets for this seed
