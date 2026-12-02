"""Hook installation by scripts/new_worktree.sh: where the hooks go, what happens to a hook that is
not ours, and what a failure leaves behind.

Run:  uv run --extra dev pytest tests/code/test_hook_install.py -q
"""
import os

import pytest

from test_push_guard import install, origin_ref, push, raw_worktree
from test_worktree_identity import Sandbox


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


def hooks(sb):
    d = sb.shared / ".git" / "hooks"
    d.mkdir(exist_ok=True)
    return d


def script(sb, *args, env=None, agent="emily"):
    return sb.run(["bash", str(sb.shared / "scripts" / "new_worktree.sh"), *args], cwd=sb.shared,
                  env=env or sb.env_for(agent), check=False)


def foreign(path, text="#!/bin/sh\necho FOREIGN-RAN >&2\nexit 0\n"):
    path.write_text(text)
    path.chmod(0o755)


def shim_dir(tmp_path, name, body):
    d = tmp_path / "shim"
    d.mkdir(exist_ok=True)
    (d / name).write_text("#!/bin/sh\n" + body)
    (d / name).chmod(0o755)
    return d


def no_worktree(sb, branch="feat/emily-x"):
    assert not sb.wt("emily").exists()
    p = sb.run(["git", "rev-parse", "--verify", "-q", f"refs/heads/{branch}"], cwd=sb.shared, env=sb.env_for(), check=False)
    assert p.returncode != 0, "the branch was left behind"


# ===================================================== core.hooksPath
def test_a_hooks_path_elsewhere_is_rejected_before_anything_is_created(sb):
    sb.run(["git", "config", "--local", "core.hooksPath", str(sb.root / "other-hooks")], cwd=sb.shared, env=sb.env_for())
    p = script(sb, "emily", "feat/emily-x")
    assert p.returncode != 0 and "core.hooksPath" in p.stderr and str(sb.root / "other-hooks") in p.stderr
    no_worktree(sb)
    assert not (hooks(sb) / "pre-push").exists()


def test_the_guard_really_would_be_bypassed_under_a_hooks_path_elsewhere(sb):
    """Why the script refuses: git runs hooks from core.hooksPath, not from .git/hooks."""
    install(sb)                                              # hook in .git/hooks
    sb.run(["git", "config", "--local", "core.hooksPath", str(sb.root / "other-hooks")], cwd=sb.shared, env=sb.env_for())
    wt, env = raw_worktree(sb)
    before = origin_ref(sb, "refs/heads/main")
    assert push(sb, wt, env, "origin", "HEAD:main").returncode == 0
    assert origin_ref(sb, "refs/heads/main") != before


@pytest.mark.parametrize("value", [".git/hooks", "{abs}"])
def test_a_hooks_path_that_is_the_default_directory_is_accepted(sb, value):
    value = value.format(abs=str(sb.shared / ".git" / "hooks"))
    sb.run(["git", "config", "--local", "core.hooksPath", value], cwd=sb.shared, env=sb.env_for())
    p = script(sb, "emily", "feat/emily-x")
    assert p.returncode == 0, p.stderr
    assert (hooks(sb) / "pre-push").exists()


def test_without_a_hooks_path_nothing_changes(sb):
    assert script(sb, "emily", "feat/emily-x").returncode == 0


# ===================================================== a hook that is not ours
def test_a_foreign_pre_push_hook_is_kept_as_pre_push_local_and_still_runs(sb):
    foreign(hooks(sb) / "pre-push")
    p = script(sb, "emily", "feat/emily-x")
    assert p.returncode == 0 and "pre-push.local" in p.stdout
    assert "FOREIGN-RAN" in (hooks(sb) / "pre-push.local").read_text()
    wt, env = raw_worktree(sb)
    ok = push(sb, wt, env, "origin", "otto/phase2:otto/phase2")
    assert ok.returncode == 0 and "FOREIGN-RAN" in ok.stderr           # the earlier check still runs


def test_the_foreign_hook_can_still_refuse_a_branch_push(sb):
    foreign(hooks(sb) / "pre-push", "#!/bin/sh\necho local-policy >&2\nexit 1\n")
    script(sb, "emily", "feat/emily-x")
    wt, env = raw_worktree(sb)
    p = push(sb, wt, env, "origin", "otto/phase2:otto/phase2")
    assert p.returncode != 0 and "local-policy" in p.stderr and origin_ref(sb, "refs/heads/otto/phase2") is None


def test_the_foreign_hook_receives_the_pushed_refs_on_stdin(sb, tmp_path):
    seen = tmp_path / "stdin.txt"
    foreign(hooks(sb) / "pre-push", f'#!/bin/sh\ncat > "{seen}"\necho "args: $1 $2" >> "{seen}"\n')
    script(sb, "emily", "feat/emily-x")
    wt, env = raw_worktree(sb)
    assert push(sb, wt, env, "origin", "otto/phase2:otto/phase2").returncode == 0
    text = seen.read_text()
    assert "refs/heads/otto/phase2" in text and "args: origin" in text


def test_a_refused_main_push_does_not_run_the_foreign_hook(sb):
    foreign(hooks(sb) / "pre-push")
    script(sb, "emily", "feat/emily-x")
    wt, env = raw_worktree(sb)
    p = push(sb, wt, env, "origin", "HEAD:main")
    assert p.returncode != 0 and "would update main" in p.stderr and "FOREIGN-RAN" not in p.stderr


def test_a_second_foreign_hook_is_never_overwritten(sb):
    foreign(hooks(sb) / "pre-push", "#!/bin/sh\n# one\n")
    foreign(hooks(sb) / "pre-push.local", "#!/bin/sh\n# two\n")
    p = script(sb, "emily", "feat/emily-x")
    assert p.returncode != 0 and "pre-push.local" in p.stderr
    assert "# one" in (hooks(sb) / "pre-push").read_text() and "# two" in (hooks(sb) / "pre-push.local").read_text()
    no_worktree(sb)


def test_our_own_older_hook_is_replaced_without_a_local_copy(sb):
    install(sb)
    (hooks(sb) / "pre-push").write_text("#!/usr/bin/env bash\n# older version: NF1_ALLOW_MAIN_PUSH\nexit 0\n")
    sb.run(["git", "worktree", "remove", "--force", str(sb.wt("emily"))], cwd=sb.shared, env=sb.env_for())
    sb.run(["git", "branch", "-D", "feat/emily-x"], cwd=sb.shared, env=sb.env_for())
    assert script(sb, "emily", "feat/emily-y").returncode == 0
    assert not (hooks(sb) / "pre-push.local").exists()
    assert "older version" not in (hooks(sb) / "pre-push").read_text()


def test_a_foreign_commit_msg_hook_is_refused_not_replaced(sb):
    foreign(hooks(sb) / "commit-msg", "#!/bin/sh\n# theirs\n")
    p = script(sb, "emily", "feat/emily-x")
    assert p.returncode != 0 and "commit-msg" in p.stderr
    assert "# theirs" in (hooks(sb) / "commit-msg").read_text()
    no_worktree(sb)


# ===================================================== failure leaves nothing half-done
def test_a_failed_pre_push_install_creates_no_worktree_and_a_rerun_succeeds(sb, tmp_path):
    sb.run(["git", "config", "--local", "push.default", "upstream"], cwd=sb.shared, env=sb.env_for())
    shim = shim_dir(tmp_path, "cp", 'case "$*" in *"/.pre-push."*) exit 1;; esac\nexec /bin/cp "$@"\n')
    env = {**sb.env_for("emily"), "PATH": f"{shim}:{os.environ['PATH']}"}
    p = script(sb, "emily", "feat/emily-x", env=env)
    assert p.returncode != 0
    no_worktree(sb)
    assert sb.run(["git", "config", "--local", "push.default"], cwd=sb.shared, env=sb.env_for()).stdout.strip() == "upstream"
    again = script(sb, "emily", "feat/emily-x")                       # same command, no cleanup needed
    assert again.returncode == 0, again.stderr
    assert (hooks(sb) / "pre-push").exists()


def test_a_failure_after_the_worktree_exists_rolls_it_back(sb, tmp_path):
    real = sb.run(["which", "git"], cwd=sb.shared, env=sb.env_for()).stdout.strip()
    shim = shim_dir(tmp_path, "git", f'case "$*" in *"--worktree user.name"*) exit 1;; esac\nexec {real} "$@"\n')
    env = {**sb.env_for("emily"), "PATH": f"{shim}:{os.environ['PATH']}"}
    p = script(sb, "emily", "feat/emily-x", env=env)
    assert p.returncode != 0
    no_worktree(sb)
    assert script(sb, "emily", "feat/emily-x").returncode == 0


def test_a_failure_restores_a_foreign_hook_it_was_about_to_move(sb, tmp_path):
    foreign(hooks(sb) / "pre-push", "#!/bin/sh\n# theirs\n")
    shim = shim_dir(tmp_path, "mv", 'case "$*" in *"/.pre-push."*) exit 1;; esac\nexec /bin/mv "$@"\n')
    env = {**sb.env_for("emily"), "PATH": f"{shim}:{os.environ['PATH']}"}
    assert script(sb, "emily", "feat/emily-x", env=env).returncode != 0
    assert "# theirs" in (hooks(sb) / "pre-push").read_text() and not (hooks(sb) / "pre-push.local").exists()


def test_an_approved_main_push_still_runs_the_foreign_hook(sb):
    foreign(hooks(sb) / "pre-push")
    script(sb, "emily", "feat/emily-x")
    wt, env = raw_worktree(sb)
    p = push(sb, wt, env, "origin", "HEAD:main", extra_env={"NF1_ALLOW_MAIN_PUSH": "1"})
    assert p.returncode == 0 and "FOREIGN-RAN" in p.stderr
