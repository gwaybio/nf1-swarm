"""Offline unit and CLI tests for H7b question mining & queue engineering."""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft7Validator

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import question_queue as qq  # noqa: E402


def _valid_candidate(**overrides):
    base = {
        "question_id": "Q_0123abcd",
        "question": "Does trametinib preserve visual acuity in pediatric NF1 optic pathway gliomas?",
        "source_pmid": "PMID:35123456",
        "source_year": 2022,
        "discussion_quote": "Whether trametinib preserves long-term visual acuity in young children with NF1-associated optic pathway gliomas remains an open clinical question.",
        "trigger": "paper_discussion",
        "status": "candidate",
        "github_issue": None,
        "created_date": "2026-12-28",
    }
    base.update(overrides)
    return base


def test_schema_is_valid_draft7_and_enforces_constraints():
    schema_path = REPO / "questions" / "schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft7Validator.check_schema(schema)
    validator = Draft7Validator(schema)

    assert list(validator.iter_errors(_valid_candidate())) == []
    # Nullable fields are valid for non-paper triggers
    assert list(
        validator.iter_errors(
            _valid_candidate(
                source_pmid=None,
                source_year=None,
                discussion_quote=None,
                trigger="asked_pi",
            )
        )
    ) == []

    # Invalid cases must fail
    bad_cases = [
        _valid_candidate(question_id="Q_123"),
        _valid_candidate(question_id="Q_GGGGGGGG"),
        _valid_candidate(question="Too short"),
        _valid_candidate(trigger="invalid_trigger"),
        _valid_candidate(status="accepted"),
        _valid_candidate(created_date="12/28/2026"),
        _valid_candidate(source_pmid="not-a-pmid"),
        _valid_candidate(github_issue=0),
        {**_valid_candidate(), "unexpected_field": True},
    ]
    for bad in bad_cases:
        assert list(validator.iter_errors(bad)), f"Expected schema error for {bad}"


def test_record_mined_appends_and_dedups_against_backlog_and_assertions(tmp_path):
    backlog = tmp_path / "backlog.jsonl"
    candidates = [
        # Novel question (minimal fields -> defaults filled and validated)
        {
            "question": "Does trametinib preserve visual acuity in pediatric NF1 optic pathway gliomas?",
            "source_pmid": "35123456",
            "source_year": 2022,
            "discussion_quote": "Long-term visual acuity preservation with trametinib in NF1 OPG remains unknown.",
        },
        # Intra-batch duplicate with slightly different casing/punctuation
        {
            "question": "  does trametinib preserve visual acuity in pediatric NF1 optic pathway gliomas  ",
            "source_pmid": "PMID:35123456",
            "source_year": 2022,
            "discussion_quote": "Duplicate quote.",
        },
        # Covered by accepted Assertion A0001 (selumetinib pain in NF1 PN)
        {
            "question": "Does selumetinib reduce pain in people with NF1 and plexiform neurofibromas?",
            "source_pmid": "PMID:32187457",
            "source_year": 2020,
            "discussion_quote": "Whether selumetinib reduces PN pain remains under study.",
        },
        # Covered by accepted Assertion A0002 (statins cognitive outcomes in NF1)
        {
            "question": "Do statins improve cognitive outcomes in children with NF1?",
            "source_pmid": "PMID:24344001",
            "source_year": 2014,
            "discussion_quote": "Whether statins translate mouse cognitive improvements to NF1 patients is unclear.",
        },
        # Covered by accepted Assertion A0003 (CDKN2A loss -> MPNST)
        {
            "question": "Does CDKN2A loss drive transformation of plexiform neurofibroma into MPNST?",
            "source_pmid": "PMID:25000001",
            "source_year": 2015,
            "discussion_quote": "The role of CDKN2A loss in malignant transformation warrants confirmation.",
        },
        # Invalid candidate (bad trigger)
        {
            "question": "Does mirdametinib shrink cutaneous neurofibromas in adults with NF1?",
            "trigger": "unknown_source",
        },
    ]

    res = qq.record_mined_questions(
        candidates,
        repo_root=REPO,
        backlog_path=backlog,
        today_iso="2026-12-28",
    )
    assert res["checked"] == 6
    assert len(res["recorded"]) == 1
    assert res["recorded"][0]["source_pmid"] == "PMID:35123456"
    assert res["recorded"][0]["question_id"].startswith("Q_")
    assert len(res["invalid"]) == 1
    assert len(res["duplicates"]) == 4

    dup_reasons = [r for d in res["duplicates"] for r in d["reasons"]]
    assert any("in_backlog" in r for r in dup_reasons)
    assert any("covered_by_assertion:A0001" in r for r in dup_reasons)
    assert any("covered_by_assertion:A0002" in r for r in dup_reasons)
    assert any("covered_by_assertion:A0003" in r for r in dup_reasons)

    # Backlog file has exactly 1 JSONL line
    lines = backlog.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1

    # Re-running the same novel question dedups against persisted backlog.jsonl
    res2 = qq.record_mined_questions(
        [candidates[0]],
        repo_root=REPO,
        backlog_path=backlog,
        today_iso="2026-12-28",
    )
    assert res2["recorded"] == []
    assert len(res2["duplicates"]) == 1
    assert any("in_backlog" in r for r in res2["duplicates"][0]["reasons"])


def test_record_mined_dry_run_does_not_write_backlog(tmp_path):
    backlog = tmp_path / "backlog.jsonl"
    res = qq.record_mined_questions(
        [{"question": "Does cabozantinib reduce plexiform neurofibroma volume in adults with NF1?"}],
        repo_root=REPO,
        backlog_path=backlog,
        dry_run=True,
    )
    assert res["dry_run"] is True
    assert len(res["recorded"]) == 1
    assert not backlog.exists()


def test_queue_questions_dry_run_dedup_well_formedness_and_max_new(tmp_path):
    backlog = tmp_path / "backlog.jsonl"
    records = [
        # Valid novel question 1 (contains an @handle that must be stripped)
        _valid_candidate(
            question_id="Q_11111111",
            question="Does cabozantinib shrink progressive plexiform neurofibromas in adults with NF1?",
            discussion_quote="Per @researcher, prospective trials of cabozantinib in adults are needed.",
        ),
        # Valid novel question 2 (tests --max-new cap)
        _valid_candidate(
            question_id="Q_22222222",
            question="How often do NF1 cutaneous neurofibromas undergo spontaneous regression after pregnancy?",
        ),
        # Duplicate of an OPEN [QUESTION] issue
        _valid_candidate(
            question_id="Q_33333333",
            question="Does trametinib preserve visual acuity in pediatric NF1 optic pathway gliomas?",
        ),
        # Duplicate of a CLOSED [QUESTION] issue
        _valid_candidate(
            question_id="Q_44444444",
            question="What is the optimal surveillance MRI interval for asymptomatic NF1 brain tumors?",
        ),
        # Duplicate of accepted Assertion A0004 (SPRED1)
        _valid_candidate(
            question_id="Q_55555555",
            question="Do heterozygous germline pathogenic SPRED1 variants cause cafe-au-lait macules without neurofibromas?",
        ),
        # Malformed: too short
        _valid_candidate(
            question_id="Q_66666666",
            question="Why NF1?",
        ),
        # Malformed: declarative sentence without question mark
        _valid_candidate(
            question_id="Q_77777777",
            question="Long-term outcomes of MEK inhibition in NF1 remain poorly characterized.",
        ),
        # Already queued -> ignored when reading backlog
        _valid_candidate(
            question_id="Q_88888888",
            question="Does mirdametinib improve quality of life in adults with NF1 plexiform neurofibromas?",
            status="queued",
            github_issue=9999,
        ),
    ]
    qq.write_backlog_atomic(backlog, records)

    existing_issues = [
        {
            "number": 9100,
            "state": "OPEN",
            "title": "[QUESTION] Does trametinib preserve visual acuity in pediatric NF1 optic pathway gliomas?",
            "labels": [{"name": "question"}, {"name": "stan"}],
            "body": "### Scientific question\n\nDoes trametinib preserve visual acuity in pediatric NF1 optic pathway gliomas?\n",
            "url": "https://github.com/gwaybio/nf1-swarm/issues/9100",
        },
        {
            "number": 9101,
            "state": "CLOSED",
            "title": "[QUESTION] What is the optimal surveillance MRI interval for asymptomatic NF1 brain tumors?",
            "labels": [{"name": "question"}, {"name": "stan"}],
            "body": "",
            "url": "https://github.com/gwaybio/nf1-swarm/issues/9101",
        },
    ]

    res = qq.queue_questions(
        repo_root=REPO,
        backlog_path=backlog,
        issues=existing_issues,
        max_new=1,
        dry_run=True,
    )
    assert res["dry_run"] is True
    assert len(res["created"]) == 1
    created = res["created"][0]
    assert created["question_id"] == "Q_11111111"
    assert created["title"].startswith("[QUESTION] ")
    assert created["labels"] == ["question", "stan"]
    assert "### Scientific question" in created["body"]
    assert "### Source / trigger" in created["body"]
    assert "@" not in created["title"]
    assert "@" not in created["body"]

    # Now run with higher max_new to verify all dedups and malformed skips
    res_all = qq.queue_questions(
        repo_root=REPO,
        backlog_path=backlog,
        issues=existing_issues,
        max_new=10,
        dry_run=True,
    )
    assert [c["question_id"] for c in res_all["created"]] == ["Q_11111111", "Q_22222222"]
    assert {d["question_id"] for d in res_all["duplicates"]} == {"Q_33333333", "Q_44444444", "Q_55555555"}
    assert {m["question_id"] for m in res_all["skipped_malformed"]} == {"Q_66666666", "Q_77777777"}

    # Dry run must not mutate backlog status
    persisted = qq.load_backlog(backlog)
    assert next(r for r in persisted if r["question_id"] == "Q_11111111")["status"] == "candidate"


def test_list_ready_parses_open_question_issues_and_ignores_others():
    issues = [
        {
            "number": 9502,
            "state": "OPEN",
            "title": "[QUESTION] Bare title question without form body?",
            "labels": [{"name": "question"}, {"name": "stan"}],
            "body": "Source: PMID:39999999",
            "url": "https://github.com/gwaybio/nf1-swarm/issues/9502",
        },
        {
            "number": 9500,
            "state": "OPEN",
            "title": "[QUESTION] Short title",
            "labels": [{"name": "question"}, {"name": "stan"}],
            "body": (
                "### Scientific question\n\n"
                "Does early MEK inhibition prevent scoliosis progression in NF1 children?\n\n"
                "### Source / trigger\n\n"
                "paper_discussion\n\n"
                "### Additional context or references (optional)\n\n"
                "- Source: PMID:38888888 (2024)\n"
            ),
            "url": "https://github.com/gwaybio/nf1-swarm/issues/9500",
        },
        {
            "number": 9501,
            "state": "CLOSED",
            "title": "[QUESTION] Closed question should be ignored?",
            "labels": [{"name": "question"}, {"name": "stan"}],
            "body": "",
            "url": "https://github.com/gwaybio/nf1-swarm/issues/9501",
        },
        {
            "number": 9499,
            "state": "OPEN",
            "title": "[DIRK] Read: Some paper — PMID:37777777 — OA",
            "labels": [{"name": "dirk"}, {"name": "paper"}],
            "body": "",
            "url": "https://github.com/gwaybio/nf1-swarm/issues/9499",
        },
    ]

    ready = qq.list_ready_questions(issues, limit=10)
    assert [r["issue_number"] for r in ready] == [9500, 9502]
    assert ready[0]["question"] == "Does early MEK inhibition prevent scoliosis progression in NF1 children?"
    assert ready[0]["trigger"] == "paper_discussion"
    assert ready[0]["source_pmid"] == "PMID:38888888"
    assert ready[1]["question"] == "Bare title question without form body?"
    assert ready[1]["source_pmid"] == "PMID:39999999"

    limited = qq.list_ready_questions(issues, limit=1)
    assert [r["issue_number"] for r in limited] == [9500]


def test_cli_subcommands_offline_roundtrip(tmp_path):
    backlog = tmp_path / "backlog.jsonl"
    in_file = tmp_path / "mined.json"
    issues_file = tmp_path / "issues.json"

    in_file.write_text(
        json.dumps(
            [
                {
                    "question": "Does intermittent dosing of selumetinib maintain plexiform neurofibroma shrinkage in NF1?",
                    "discussion_quote": "Intermittent dosing schedules merit prospective testing.",
                    "source_year": 2024,
                }
            ]
        ),
        encoding="utf-8",
    )
    issues_file.write_text(
        json.dumps(
            [
                {
                    "number": 9600,
                    "state": "OPEN",
                    "title": "[QUESTION] Does mirdametinib reduce neuropathic pain in adult NF1?",
                    "labels": [{"name": "question"}, {"name": "stan"}],
                    "body": "",
                    "url": "https://github.com/gwaybio/nf1-swarm/issues/9600",
                }
            ]
        ),
        encoding="utf-8",
    )

    rec_proc = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "question_queue.py"),
            "--repo-root",
            str(REPO),
            "--backlog",
            str(backlog),
            "record-mined",
            "--input",
            str(in_file),
            "--source-pmid",
            "PMID:38123456",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rec_out = json.loads(rec_proc.stdout)
    assert len(rec_out["recorded"]) == 1

    q_proc = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "question_queue.py"),
            "--repo-root",
            str(REPO),
            "--backlog",
            str(backlog),
            "queue-questions",
            "--issues-json",
            str(issues_file),
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    q_out = json.loads(q_proc.stdout)
    assert len(q_out["created"]) == 1
    assert q_out["created"][0]["dry_run"] is True

    list_proc = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "question_queue.py"),
            "--repo-root",
            str(REPO),
            "list-ready",
            "--issues-json",
            str(issues_file),
            "--limit",
            "5",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    list_out = json.loads(list_proc.stdout)
    assert [i["issue_number"] for i in list_out] == [9600]


def test_claim_pipeline_syntax_and_non_breaking_h7b_hook():
    pipeline_path = REPO / "scripts" / "workflows" / "claim_pipeline.py"
    source = pipeline_path.read_text(encoding="utf-8")
    # run_workflow executes scripts with top-level await enabled
    compile(source, str(pipeline_path), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    tree = ast.parse(source, filename=str(pipeline_path))

    assert 'args.get("auto_queue_questions", False)' in source
    assert '"open_questions"' in source
    assert '"--push"' in source
    assert '"--source-issue"' in source

    # Verify open_questions is optional (NOT in DIRK_SCHEMA["required"])
    dirk_schema_node = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "DIRK_SCHEMA":
                    dirk_schema_node = node.value
    assert dirk_schema_node is not None
    dirk_schema = ast.literal_eval(dirk_schema_node)
    assert "open_questions" in dirk_schema["properties"]
    assert "open_questions" not in dirk_schema["required"]


def test_schema_supports_otto_qc_lifecycle_fields_and_rejects_bad_qc_values():
    schema_path = REPO / "questions" / "schema.json"
    validator = qq.load_schema_validator(schema_path)

    valid_qc_rows = [
        _valid_candidate(
            question_id="q_0123abcd",
            status="raw",
            source_issue=4321,
        ),
        _valid_candidate(
            question_id="Q0001",
            status="ready",
            source_issue=4321,
            target_entities=[
                {"name": "trametinib", "curie": "CHEBI:75998", "label": "trametinib"},
                {"name": "optic pathway glioma", "curie": "MONDO:0016686", "label": "optic pathway glioma"},
            ],
            merged_into=None,
            merged_sources=[
                {
                    "source_pmid": "PMID:35123456",
                    "source_issue": 4321,
                    "discussion_quote": "Long-term visual acuity preservation remains open.",
                    "source_year": 2022,
                }
            ],
            split_from="Q_abcdef12",
            drop_reason=None,
            corpus_claim_count=12,
            corpus_pmid_count=4,
            curated_by="otto",
            curated_date="2026-12-28",
        ),
        _valid_candidate(
            question_id="Q_abcdef12",
            status="merged",
            merged_into="Q0001",
            curated_by="otto",
            curated_date="2026-12-28",
        ),
        _valid_candidate(
            question_id="Q_fedcba98",
            status="dropped",
            drop_reason="Out of scope for NF1 corpus.",
            curated_by="otto",
            curated_date="2026-12-28",
        ),
    ]
    for row in valid_qc_rows:
        assert list(validator.iter_errors(row)) == [], f"Unexpected error for {row}"

    bad_qc_rows = [
        _valid_candidate(source_issue=0),
        _valid_candidate(target_entities=[{"name": "NF1", "curie": "MONDO:0018975"}]),  # missing label
        _valid_candidate(target_entities=[{"name": "NF1", "curie": "MONDO:0018975", "label": "NF1", "extra": 1}]),
        _valid_candidate(merged_into="BAD_ID"),
        _valid_candidate(split_from="Q_12"),
        _valid_candidate(corpus_claim_count=-1),
        _valid_candidate(corpus_pmid_count=-2),
        _valid_candidate(curated_date="2026/12/28"),
        _valid_candidate(merged_sources=[{"source_pmid": "bad-pmid"}]),
    ]
    for bad in bad_qc_rows:
        assert list(validator.iter_errors(bad)), f"Expected schema error for {bad}"


def test_record_mined_populates_source_issue_status_raw_and_deterministic_id(tmp_path):
    backlog = tmp_path / "backlog.jsonl"
    in_file = tmp_path / "mined.json"
    q_text = "Does intermittent MEK inhibition reduce toxicity without loss of NF1 PN response?"
    in_file.write_text(
        json.dumps([{"question": q_text, "discussion_quote": "Intermittent schedules merit study.", "source_year": 2026}]),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "question_queue.py"),
            "--repo-root",
            str(REPO),
            "--backlog",
            str(backlog),
            "record-mined",
            "--input",
            str(in_file),
            "--source-pmid",
            "PMID:43099999",
            "--source-issue",
            "8765",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout)
    assert len(out["recorded"]) == 1
    rec = out["recorded"][0]
    assert rec["status"] == "raw"
    assert rec["source_issue"] == 8765
    assert rec["source_pmid"] == "PMID:43099999"
    assert rec["question_id"] == qq.make_question_id(q_text, "PMID:43099999")


def test_record_mined_and_push_uses_temp_worktree_without_dirtying_repo(tmp_path):
    bare = tmp_path / "origin.git"
    repo = tmp_path / "checkout"
    lock_file = tmp_path / "push.lock"

    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=repo, check=True, capture_output=True)

    # Seed schema.json in repo and push initial commit to bare origin/main
    (repo / "questions").mkdir(parents=True)
    (repo / "questions" / "schema.json").write_text(
        (REPO / "questions" / "schema.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    init_env = {
        "PATH": subprocess.os.environ.get("PATH", ""),
        "GIT_AUTHOR_NAME": "Emily (nf1-swarm)",
        "GIT_AUTHOR_EMAIL": "emily@nf1-swarm.bot",
        "GIT_COMMITTER_NAME": "Emily (nf1-swarm)",
        "GIT_COMMITTER_EMAIL": "emily@nf1-swarm.bot",
    }
    subprocess.run(["git", "add", "questions/schema.json"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "chore: seed schema\n\nCo-authored-by: Gregory Way <gregory.way@gmail.com>"],
        cwd=repo,
        env=init_env,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "push", "-u", "origin", "main"], cwd=repo, check=True, capture_output=True)

    res = qq.record_mined_and_push(
        [
            {
                "question": "Does early MEK inhibitor initiation prevent malignant transformation in NF1?",
                "discussion_quote": "Whether early MEK inhibition prevents malignant transformation remains open.",
                "source_year": 2026,
            }
        ],
        repo_root=repo,
        default_source_pmid="PMID:43011762",
        default_source_issue=9123,
        today_iso="2026-12-28",
        lock_path=lock_file,
        bot_name="Graude (nf1-swarm)",
        bot_email="graude@nf1-swarm.bot",
    )
    assert res["pushed"] is True
    assert res["pushed_sha"]
    assert len(res["recorded"]) == 1
    assert res["recorded"][0]["status"] == "raw"
    assert res["recorded"][0]["source_issue"] == 9123

    # Source checkout must remain completely clean (questions/backlog.jsonl never written there)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True)
    assert status.stdout.strip() == ""
    assert not (repo / "questions" / "backlog.jsonl").exists()

    # Temp worktree must be cleaned up (only the main checkout remains)
    wt_list = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True)
    assert wt_list.stdout.count("worktree ") == 1

    # Commit landed on origin/main with trailer and valid JSONL row
    show_msg = subprocess.run(
        ["git", "log", "-1", "--format=%B", "refs/heads/main"],
        cwd=bare,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "Co-authored-by: Gregory Way <gregory.way@gmail.com>" in show_msg

    blob = subprocess.run(
        ["git", "show", "refs/heads/main:questions/backlog.jsonl"],
        cwd=bare,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rows = [json.loads(line) for line in blob.splitlines() if line.strip()]
    assert len(rows) == 1
    assert rows[0]["source_issue"] == 9123
    assert rows[0]["status"] == "raw"


def test_repo_backlog_jsonl_validates_against_schema():
    backlog = REPO / "questions" / "backlog.jsonl"
    if not backlog.is_file():
        return
    validator = qq.load_schema_validator(REPO / "questions" / "schema.json")
    rows = qq.load_backlog(backlog)
    assert len(rows) >= 22
    for row in rows:
        errors = list(validator.iter_errors(row))
        assert errors == [], f"Backlog row failed schema validation: {row.get('question_id')}: {errors}"
