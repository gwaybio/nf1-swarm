"""Real-git tests: a branch cut by plain `git worktree add` must not be able to update main.

The mechanism (reproduced here): with push.default=upstream in the shared config and a branch whose
upstream is origin/main (what `git worktree add -b <b> <path> origin/main` sets), even the
explicit `git push origin <b>` updates origin/main, not origin/<b>. Two guards are tested:
the shared push.default (set by scripts/new_worktree.sh) and the pre-push hook
(scripts/refuse_main_push.sh).

Run:  uv run --extra dev pytest tests/test_push_guard.py -q
"""
import os

import pytest

from test_worktree_identity import Sandbox


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


def origin_ref(sb, ref):
    p = sb.run(["git", "rev-parse", "--verify", "-q", ref], cwd=sb.origin, env=sb.env_for(), check=False)
    return p.stdout.strip() or None


def raw_worktree(sb, branch="otto/phase2", filename="AGENTS.md"):
    """A branch cut exactly like Otto's: plain `git worktree add -b`, upstream origin/main."""
    env = sb.env_for("otto")
    wt = sb.root / "raw-otto"
    sb.run(["git", "worktree", "add", "-q", "-b", branch, str(wt), "origin/main"], cwd=sb.shared, env=env)
    sb.run(["git", "config", "user.name", "Otto (nf1-swarm)"], cwd=wt, env=env)
    sb.run(["git", "config", "user.email", "otto@nf1-swarm.bot"], cwd=wt, env=env)
    (wt / filename).parent.mkdir(parents=True, exist_ok=True)
    (wt / filename).write_text("accepted-claim edit\n")
    sb.run(["git", "add", "-A"], cwd=wt, env=env)
    sb.run(["git", "commit", "-q", "-m", "change", "--no-verify"], cwd=wt, env=env)
    return wt, env


def push(sb, wt, env, *args, extra_env=None):
    return sb.run(["git", "push", "-q", *args], cwd=wt, env={**env, **(extra_env or {})}, check=False)


def set_shared(sb, key, value):
    sb.run(["git", "config", "--local", key, value], cwd=sb.shared, env=sb.env_for())


def install(sb):
    """What an agent's first scripts/new_worktree.sh run does to the shared repo."""
    sb.new_worktree("emily", "feat/emily-x")


# ---- the mechanism --------------------------------------------------------------------------
def test_without_any_guard_an_explicit_branch_push_moves_main(sb):
    set_shared(sb, "push.default", "upstream")
    wt, env = raw_worktree(sb)
    assert sb.run(["git", "rev-parse", "--abbrev-ref", "@{upstream}"], cwd=wt, env=env).stdout.strip() == "origin/main"
    before = origin_ref(sb, "refs/heads/main")
    p = push(sb, wt, env, "origin", "otto/phase2")                 # the explicit form
    assert p.returncode == 0, p.stderr
    assert origin_ref(sb, "refs/heads/main") != before             # main moved
    assert origin_ref(sb, "refs/heads/otto/phase2") is None        # the branch was never created


@pytest.mark.parametrize("value, moves_main", [("upstream", True), ("simple", False), ("current", False), ("matching", False)])
def test_only_push_default_upstream_sends_the_branch_to_main(sb, value, moves_main):
    set_shared(sb, "push.default", value)
    wt, env = raw_worktree(sb)
    before = origin_ref(sb, "refs/heads/main")
    push(sb, wt, env, "origin", "otto/phase2")
    assert (origin_ref(sb, "refs/heads/main") != before) is moves_main


def test_the_full_refspec_form_is_safe_even_under_upstream(sb):
    set_shared(sb, "push.default", "upstream")
    wt, env = raw_worktree(sb)
    before = origin_ref(sb, "refs/heads/main")
    assert push(sb, wt, env, "origin", "otto/phase2:otto/phase2").returncode == 0
    assert origin_ref(sb, "refs/heads/main") == before and origin_ref(sb, "refs/heads/otto/phase2")


# ---- guard 1: the shared push.default -------------------------------------------------------
@pytest.mark.parametrize("old, new", [("upstream", "current"), ("tracking", "current"), ("matching", "current"),
                                      ("simple", "simple"), ("current", "current")])
def test_new_worktree_script_fixes_a_risky_shared_push_default_and_leaves_a_safe_one(sb, old, new):
    set_shared(sb, "push.default", old)
    p = sb.new_worktree("emily", "feat/emily-x")
    got = sb.run(["git", "config", "--local", "--get", "push.default"], cwd=sb.shared, env=sb.env_for()).stdout.strip()
    assert got == new
    assert (f"push.default {old} -> current" in p.stdout) is (old != new)


def test_after_the_script_ran_a_raw_worktree_no_longer_reaches_main(sb):
    set_shared(sb, "push.default", "upstream")
    install(sb)
    wt, env = raw_worktree(sb)
    before = origin_ref(sb, "refs/heads/main")
    assert push(sb, wt, env, "origin", "otto/phase2").returncode == 0
    assert origin_ref(sb, "refs/heads/main") == before
    assert origin_ref(sb, "refs/heads/otto/phase2")


# ---- guard 2: the pre-push hook -------------------------------------------------------------
def test_the_script_installs_the_pre_push_hook_next_to_commit_msg(sb):
    install(sb)
    for name in ("commit-msg", "pre-push"):
        hook = sb.shared / ".git" / "hooks" / name
        assert hook.exists() and hook.stat().st_mode & 0o111


@pytest.mark.parametrize("args", [("origin", "otto/phase2"), ("origin", "otto/phase2:main"), ("origin", "HEAD:main"),
                                  ("origin", "+otto/phase2:refs/heads/main"), ("origin", ":main")])
def test_the_hook_refuses_every_push_that_would_update_or_delete_main(sb, args):
    install(sb)
    set_shared(sb, "push.default", "upstream")          # undo guard 1: the hook must hold on its own
    wt, env = raw_worktree(sb)
    before = origin_ref(sb, "refs/heads/main")
    p = push(sb, wt, env, *args)
    assert p.returncode != 0 and "would update main" in p.stderr, p.stderr
    assert origin_ref(sb, "refs/heads/main") == before


@pytest.mark.parametrize("filename", [
    "claims/pending/x.json", "README.md", "scripts/x.py",
    "scientific-governance/required-graph-assertions/claim_tables/x.csv", "scientific-governance/README.md"])
def test_an_ordinary_change_may_be_pushed_to_main(sb, filename):
    install(sb)
    wt, env = raw_worktree(sb, filename=filename)
    before = origin_ref(sb, "refs/heads/main")
    assert push(sb, wt, env, "origin", "HEAD:main").returncode == 0
    assert origin_ref(sb, "refs/heads/main") != before


@pytest.mark.parametrize("filename", [
    ".agents/rules/hermes-personas.md",
    ".hermes/skills/x/SKILL.md", ".hermes/profiles/dirk/SOUL.md",
    "scientific-governance/scientific-claim-rules/claim_contract.yaml",
    "scientific-governance/claim-validation-harness/claim_validator.py",
    "scientific-governance/approved-graph-snapshots/snapshot_x.json",
    "claims/schema.json", "assertions/schema.json",
    "benchmarks/mcp_oracle/questions/approved/NF1-001.json",
    "DESIGN.md", ".github/CODEOWNERS"])
def test_any_agent_harness_or_governance_path_is_refused(sb, filename):
    install(sb)
    wt, env = raw_worktree(sb, filename=filename)
    before = origin_ref(sb, "refs/heads/main")
    p = push(sb, wt, env, "origin", "HEAD:main")
    assert p.returncode != 0 and "agent harness or scientific governance" in p.stderr, p.stderr
    assert origin_ref(sb, "refs/heads/main") == before


def test_a_push_mixing_harness_and_other_files_is_refused(sb):
    install(sb)
    wt, env = raw_worktree(sb, filename="claims/pending/x.json")
    (wt / "AGENTS.md").write_text("rule\n")
    sb.run(["git", "add", "-A"], cwd=wt, env=env)
    sb.run(["git", "commit", "-q", "-m", "more", "--no-verify"], cwd=wt, env=env)
    assert push(sb, wt, env, "origin", "HEAD:main").returncode != 0


def test_renaming_a_protected_file_out_of_harness_is_refused(sb):
    wt, env = raw_worktree(sb, filename=".agents/skills.json")
    assert push(sb, wt, env, "origin", "HEAD:main").returncode == 0
    install(sb)
    sb.run(["git", "mv", ".agents/skills.json", "skills.json"], cwd=wt, env=env)
    sb.run(["git", "commit", "-q", "-m", "rename out", "--no-verify"], cwd=wt, env=env)
    before = origin_ref(sb, "refs/heads/main")
    p = push(sb, wt, env, "origin", "HEAD:main")
    assert p.returncode != 0 and "agent harness or scientific governance" in p.stderr, p.stderr
    assert origin_ref(sb, "refs/heads/main") == before


def test_the_bare_push_is_refused_too(sb):
    install(sb)
    set_shared(sb, "push.default", "upstream")
    wt, env = raw_worktree(sb)
    before = origin_ref(sb, "refs/heads/main")
    p = push(sb, wt, env)
    assert p.returncode != 0 and origin_ref(sb, "refs/heads/main") == before


@pytest.mark.parametrize("args", [("origin", "otto/phase2:otto/phase2"), ("origin", "HEAD:refs/heads/otto/phase2"), ("-u", "origin", "otto/phase2:otto/phase2")])
def test_the_hook_lets_a_branch_push_through(sb, args):
    install(sb)
    set_shared(sb, "push.default", "upstream")
    wt, env = raw_worktree(sb)
    assert push(sb, wt, env, *args).returncode == 0
    assert origin_ref(sb, "refs/heads/otto/phase2")


def test_the_reserved_variable_lets_a_curation_push_reach_main(sb):
    install(sb)
    wt, env = raw_worktree(sb)
    before = origin_ref(sb, "refs/heads/main")
    assert push(sb, wt, env, "origin", "HEAD:main").returncode != 0
    p = push(sb, wt, env, "origin", "HEAD:main", extra_env={"NF1_ALLOW_MAIN_PUSH": "1"})
    assert p.returncode == 0 and origin_ref(sb, "refs/heads/main") != before
    assert "NF1_ALLOW_MAIN_PUSH=1, allowing" in p.stderr


@pytest.mark.parametrize("value", ["0", "", "true", "yes"])
def test_only_the_value_1_counts_as_approval(sb, value):
    install(sb)
    wt, env = raw_worktree(sb)
    assert push(sb, wt, env, "origin", "HEAD:main", extra_env={"NF1_ALLOW_MAIN_PUSH": value}).returncode != 0


def test_the_installed_hook_is_the_tracked_script(sb):
    install(sb)
    from test_worktree_identity import REPO
    assert (sb.shared / ".git" / "hooks" / "pre-push").read_bytes() == (REPO / "scripts" / "refuse_main_push.sh").read_bytes()


def test_main_among_several_refs_in_one_push_refuses_the_whole_push(sb):
    # git hands the hook refs that already exist on the remote in advertised (alphabetical) order, new
    # refs after them; so "aaa" must exist already for an allowed ref to be seen before "main".
    install(sb)
    wt, env = raw_worktree(sb)
    assert push(sb, wt, env, "origin", "HEAD:refs/heads/aaa").returncode == 0
    (wt / "second.txt").write_text("more\n")
    sb.run(["git", "add", "-A"], cwd=wt, env=env)
    sb.run(["git", "commit", "-q", "-m", "second", "--no-verify"], cwd=wt, env=env)
    main_before, aaa_before = origin_ref(sb, "refs/heads/main"), origin_ref(sb, "refs/heads/aaa")
    p = push(sb, wt, env, "origin", "HEAD:refs/heads/aaa", "HEAD:main")
    assert p.returncode != 0
    assert origin_ref(sb, "refs/heads/main") == main_before and origin_ref(sb, "refs/heads/aaa") == aaa_before


def test_hook_install_leaves_no_temp_files_and_is_executable(sb):
    install(sb)
    hooks = sb.shared / ".git" / "hooks"
    assert [f.name for f in hooks.iterdir() if f.name.startswith(".")] == []
    assert (hooks / "pre-push").stat().st_mode & 0o111


def test_a_failed_hook_copy_stops_setup_and_leaves_the_old_hook_and_no_temp_file(sb, tmp_path):
    hooks = sb.shared / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    old = hooks / "pre-push"
    old.write_text("#!/bin/sh\n# old\n")
    old.chmod(0o755)
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "cp").write_text('#!/bin/sh\ncase "$*" in *"/.pre-push."*) exit 1;; esac\nexec /bin/cp "$@"\n')
    (shim / "cp").chmod(0o755)
    env = {**sb.env_for("emily"), "PATH": f"{shim}:{os.environ['PATH']}"}
    p = sb.run(["bash", str(sb.shared / "scripts" / "new_worktree.sh"), "emily", "feat/emily-x"], cwd=sb.shared, env=env, check=False)
    assert p.returncode != 0 and "could not install the pre-push hook" in p.stderr + p.stdout
    assert "installed pre-push hook" not in p.stdout
    assert old.read_text().endswith("# old\n")
    assert [f.name for f in hooks.iterdir() if f.name.startswith(".")] == []
