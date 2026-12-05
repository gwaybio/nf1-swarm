"""Real-git tests for scripts/new_worktree.sh and scripts/enforce_coauthor.sh (commit identity).

Nothing is mocked: each test builds a scratch origin + shared clone in tmp_path, runs the actual
scripts and the actual `git commit`, then reads the history back with `git log`. The scratch
repos never touch ~/repos/nf1-swarm or any real git config.

Run:  uv run --extra dev pytest tests/code/test_worktree_identity.py -q
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent.parent
TRAILER = "Co-authored-by: Gregory Way <gregory.way@gmail.com>"
HUMAN = ("Gregory Way", "gregory.way@gmail.com")


class Sandbox:
    """A scratch origin, a shared clone named like the real one, and an isolated environment."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.home.mkdir()
        # Simulate the leak seen in a real session: the launcher's GIT_CONFIG_GLOBAL points at
        # ANOTHER agent's profile gitconfig.
        self.leaky_global = self.home / "dirk.gitconfig"
        self.leaky_global.write_text("[user]\n\tname = Dirk (nf1-swarm)\n\temail = dirk@nf1-swarm.bot\n")
        self.origin = root / "origin.git"
        self.shared = root / "nf1-swarm"

        base = self.env_for("emily")
        # origin with the real scripts committed on main
        self.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], cwd=root, env=base)
        seed = root / "seed"
        self.run(["git", "clone", "-q", str(self.origin), str(seed)], cwd=root, env=base)
        (seed / "scripts").mkdir()
        for f in ("new_worktree.sh", "enforce_coauthor.sh", "refuse_main_push.sh"):
            shutil.copy(REPO / "scripts" / f, seed / "scripts" / f)
            (seed / "scripts" / f).chmod(0o755)
        (seed / "README.md").write_text("seed\n")
        env = {**base, **self.ident_env(*HUMAN)}
        self.run(["git", "add", "-A"], cwd=seed, env=env)
        self.run(["git", "commit", "-q", "-m", "seed"], cwd=seed, env=env)  # no hook installed yet
        self.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=seed, env=env)
        self.run(["git", "clone", "-q", str(self.origin), str(self.shared)], cwd=root, env=base)

    # --- environments ---------------------------------------------------------------
    @staticmethod
    def ident_env(name, email):
        return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
                "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}

    def env_for(self, agent=None, leaky=True):
        """An agent's shell: HERMES_HOME of that agent, GIT_CONFIG_GLOBAL leaking another profile."""
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("GIT_", "HERMES_")) and k not in ("HOME", "XDG_CONFIG_HOME")}
        env.update({"HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1", "PRE_COMMIT_ALLOW_NO_CONFIG": "1"})
        env["GIT_CONFIG_GLOBAL"] = str(self.leaky_global if leaky else self.home / "empty.gitconfig")
        if agent:
            env["HERMES_HOME"] = str(self.home / ".hermes" / "profiles" / agent)
        return env

    # --- helpers --------------------------------------------------------------------
    @staticmethod
    def run(cmd, cwd, env, check=True):
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
        if check and p.returncode != 0:
            raise AssertionError(f"{cmd} failed ({p.returncode}):\n{p.stdout}\n{p.stderr}")
        return p

    def new_worktree(self, agent, branch, suffix=None, env_agent=None, check=True):
        cmd = ["bash", str(self.shared / "scripts" / "new_worktree.sh"), agent, branch] + ([suffix] if suffix else [])
        p = self.run(cmd, cwd=self.shared, env=self.env_for(env_agent or agent), check=check)
        return p

    def wt(self, agent, suffix=None):
        return self.root / f"nf1-swarm-{agent}{'-' + suffix if suffix else ''}"

    def commit(self, wt, agent, msg="change", trailer=True, extra_env=None, name="f.txt"):
        """Edit a file and `git commit -m` as `agent`'s shell would. Returns the CompletedProcess."""
        (wt / name).write_text(f"{msg} {len(list(wt.glob('*')))}\n")
        env = {**self.env_for(agent), **(extra_env or {})}
        self.run(["git", "add", "-A"], cwd=wt, env=env)
        full = f"{msg}\n\n{TRAILER}" if trailer else msg
        return self.run(["git", "commit", "-q", "-m", full], cwd=wt, env=env, check=False)

    def last(self, wt):
        p = self.run(["git", "log", "-1", "--format=%an <%ae>|%cn <%ce>"], cwd=wt, env=self.env_for())
        a, c = p.stdout.strip().split("|")
        return a, c


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


# ---- the two-worktree test Graude asked for --------------------------------------------
def test_two_worktrees_commit_alternately_with_the_right_author_each_time(sb):
    sb.new_worktree("emily", "feat/emily-x")
    sb.new_worktree("milo", "milo/stats-1")
    e, m = sb.wt("emily"), sb.wt("milo")

    order = [(e, "emily"), (m, "milo"), (e, "emily"), (m, "milo"), (e, "emily"), (m, "milo")]
    for i, (wt, agent) in enumerate(order):
        p = sb.commit(wt, agent, msg=f"commit {i} by {agent}")
        assert p.returncode == 0, p.stderr

    for wt, agent in ((e, "emily"), (m, "milo")):
        log = sb.run(["git", "log", "--format=%an <%ae>|%cn <%ce>", "origin/main..HEAD"],
                     cwd=wt, env=sb.env_for()).stdout.strip().splitlines()
        want = f"{agent.capitalize()} (nf1-swarm) <{agent}@nf1-swarm.bot>"
        assert len(log) == 3
        assert all(line == f"{want}|{want}" for line in log), log


def test_each_worktree_has_its_own_identity_in_its_own_config(sb):
    sb.new_worktree("emily", "feat/emily-x")
    sb.new_worktree("otto", "otto/y")
    for agent in ("emily", "otto"):
        got = sb.run(["git", "config", "--worktree", "--get", "user.email"], cwd=sb.wt(agent), env=sb.env_for()).stdout.strip()
        assert got == f"{agent}@nf1-swarm.bot"
    shared = sb.run(["git", "config", "--local", "--get-all", "user.name"], cwd=sb.shared, env=sb.env_for(), check=False)
    assert shared.stdout.strip() == ""        # nothing was written to the config every agent shares


# ---- wrong-identity failure modes ---------------------------
def test_a_shared_git_config_set_by_another_agent_cannot_override_the_worktree(sb):
    sb.run(["git", "config", "--local", "user.name", "Graude (nf1-swarm)"], cwd=sb.shared, env=sb.env_for())
    sb.run(["git", "config", "--local", "user.email", "graude@nf1-swarm.bot"], cwd=sb.shared, env=sb.env_for())
    p = sb.new_worktree("emily", "feat/emily-x")
    assert "SHARED .git/config still sets user.name" in p.stderr           # warns about it
    assert sb.commit(sb.wt("emily"), "emily").returncode == 0
    assert sb.last(sb.wt("emily")) == ("Emily (nf1-swarm) <emily@nf1-swarm.bot>",) * 2


def test_a_leaked_global_gitconfig_of_another_profile_cannot_override_the_worktree(sb):
    p = sb.new_worktree("emily", "feat/emily-x")          # env_for(leaky=True): global says Dirk
    assert "not emily's profile" in p.stderr
    assert sb.commit(sb.wt("emily"), "emily").returncode == 0
    assert sb.last(sb.wt("emily")) == ("Emily (nf1-swarm) <emily@nf1-swarm.bot>",) * 2


def test_the_exact_pr91_failure_is_refused_for_a_worktree_with_no_identity(sb):
    """Milo works in a plain worktree; the shared config says Otto. Before: attributed to Otto."""
    sb.run(["git", "config", "--local", "user.name", "Otto (nf1-swarm)"], cwd=sb.shared, env=sb.env_for())
    sb.run(["git", "config", "--local", "user.email", "otto@nf1-swarm.bot"], cwd=sb.shared, env=sb.env_for())
    sb.new_worktree("emily", "feat/emily-x")                # installs the shared hook
    plain = sb.root / "nf1-swarm-milo-plain"
    sb.run(["git", "worktree", "add", "-q", "-b", "milo/plain", str(plain), "origin/main"], cwd=sb.shared, env=sb.env_for("milo"))
    p = sb.commit(plain, "milo")
    assert p.returncode != 0
    assert "wrong agent" in p.stderr
    assert "Milo (nf1-swarm)" in p.stderr and "Otto (nf1-swarm)" in p.stderr
    assert "new_worktree.sh --identity-only milo" in p.stderr           # tells you how to fix it
    # and nothing was committed
    assert sb.run(["git", "rev-list", "--count", "origin/main..HEAD"], cwd=plain, env=sb.env_for()).stdout.strip() == "0"


def test_identity_only_repairs_an_existing_worktree(sb):
    sb.new_worktree("emily", "feat/emily-x")
    plain = sb.root / "nf1-swarm-milo-plain"
    sb.run(["git", "worktree", "add", "-q", "-b", "milo/plain", str(plain), "origin/main"], cwd=sb.shared, env=sb.env_for("milo"))
    assert sb.commit(plain, "milo").returncode != 0
    sb.run(["bash", str(sb.shared / "scripts" / "new_worktree.sh"), "--identity-only", "milo", str(plain)],
           cwd=sb.shared, env=sb.env_for("milo"))
    assert sb.commit(plain, "milo", msg="second try").returncode == 0
    assert sb.last(plain) == ("Milo (nf1-swarm) <milo@nf1-swarm.bot>",) * 2


def test_an_agent_that_falls_back_to_the_humans_global_identity_is_refused(sb):
    """The human exemption must not become a way for an agent to commit as Gregory."""
    sb.new_worktree("emily", "feat/emily-x")
    plain = sb.root / "nf1-swarm-emily-plain"
    sb.run(["git", "worktree", "add", "-q", "-b", "emily/plain", str(plain), "origin/main"], cwd=sb.shared, env=sb.env_for("emily"))
    human_global = sb.home / "human.gitconfig"
    human_global.write_text("[user]\n\tname = gwaybio\n\temail = gregory.way@gmail.com\n")
    p = sb.commit(plain, "emily", extra_env={"GIT_CONFIG_GLOBAL": str(human_global)})
    assert p.returncode != 0
    assert "not a swarm identity" in p.stderr


# ---- the hook on its own ---------------------------------------------------------------
def test_missing_coauthor_trailer_is_refused(sb):
    sb.new_worktree("emily", "feat/emily-x")
    p = sb.commit(sb.wt("emily"), "emily", trailer=False)
    assert p.returncode != 0 and "missing Co-authored-by" in p.stderr


def test_a_human_commit_without_trailer_is_exempt_when_no_agent_profile_is_present(sb):
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    (wt / "h.txt").write_text("human\n")
    env = {**sb.env_for(agent=None, leaky=False), **sb.ident_env(*HUMAN)}
    sb.run(["git", "add", "-A"], cwd=wt, env=env)
    assert sb.run(["git", "commit", "-q", "-m", "human work"], cwd=wt, env=env, check=False).returncode == 0


def test_an_unnamed_agent_without_the_swarm_naming_is_refused(sb):
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    p = sb.commit(wt, "emily", extra_env=sb.ident_env("emily", "emily@example.com"))
    assert p.returncode != 0 and "not a swarm identity" in p.stderr


def test_a_bad_author_is_refused_even_when_the_committer_is_correct(sb):
    sb.new_worktree("emily", "feat/emily-x")
    p = sb.commit(sb.wt("emily"), "emily", extra_env={"GIT_AUTHOR_NAME": "gwaybio", "GIT_AUTHOR_EMAIL": "gregory.way@gmail.com"})
    assert p.returncode != 0 and "author is not a swarm identity" in p.stderr


def test_name_and_email_must_agree(sb):
    sb.new_worktree("emily", "feat/emily-x")
    p = sb.commit(sb.wt("emily"), "emily", extra_env=sb.ident_env("Emily (nf1-swarm)", "otto@nf1-swarm.bot"))
    assert p.returncode != 0 and "not a swarm identity" in p.stderr


def test_per_command_environment_variables_still_work_and_are_checked(sb):
    """The documented alternative: GIT_AUTHOR_*/GIT_COMMITTER_* in the environment."""
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    ok = sb.commit(wt, "emily", extra_env=sb.ident_env("Emily (nf1-swarm)", "emily@nf1-swarm.bot"))
    assert ok.returncode == 0
    wrong = sb.commit(wt, "emily", msg="x2", extra_env=sb.ident_env("Otto (nf1-swarm)", "otto@nf1-swarm.bot"))
    assert wrong.returncode != 0 and "wrong agent" in wrong.stderr


def test_a_different_author_is_allowed_when_the_committer_is_the_running_agent(sb):
    """Cherry-picking Milo's work keeps Milo as author; Emily is the committer."""
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    env = {"GIT_AUTHOR_NAME": "Milo (nf1-swarm)", "GIT_AUTHOR_EMAIL": "milo@nf1-swarm.bot"}
    assert sb.commit(wt, "emily", extra_env=env).returncode == 0
    assert sb.last(wt) == ("Milo (nf1-swarm) <milo@nf1-swarm.bot>", "Emily (nf1-swarm) <emily@nf1-swarm.bot>")


# ---- new_worktree.sh itself ----------------------------------------------------------------
def test_script_installs_the_hook_for_every_worktree_and_is_idempotent(sb):
    sb.new_worktree("emily", "feat/emily-x")
    hook = sb.shared / ".git" / "hooks" / "commit-msg"
    assert hook.exists() and os.access(hook, os.X_OK)
    assert hook.read_text() == (REPO / "scripts" / "enforce_coauthor.sh").read_text()
    p2 = sb.new_worktree("milo", "milo/y")
    assert "installed commit-msg hook" not in p2.stdout          # unchanged, not reinstalled


def test_script_refuses_an_existing_path_and_bad_input(sb):
    sb.new_worktree("emily", "feat/emily-x")
    again = sb.new_worktree("emily", "feat/emily-y", check=False)
    assert again.returncode != 0 and "already exists" in again.stderr
    assert sb.new_worktree("Emily", "feat/z", suffix="2", check=False).returncode != 0      # upper case agent
    on_main = sb.new_worktree("emily", "main", suffix="3", check=False)                       # never on main
    assert on_main.returncode != 0 and "never create a worktree on main" in on_main.stderr
    assert sb.new_worktree("emily", "feat/valid-again", suffix="4", check=False).returncode == 0  # sanity: valid still works


def test_a_suffix_allows_several_worktrees_for_one_agent(sb):
    sb.new_worktree("emily", "feat/emily-a", suffix="a")
    sb.new_worktree("emily", "feat/emily-b", suffix="b")
    for s in ("a", "b"):
        assert sb.commit(sb.wt("emily", s), "emily", msg=f"in {s}").returncode == 0


def test_the_worktree_starts_from_origin_main(sb):
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    assert sb.run(["git", "rev-parse", "HEAD"], cwd=wt, env=sb.env_for()).stdout == \
        sb.run(["git", "rev-parse", "origin/main"], cwd=wt, env=sb.env_for()).stdout


# ---- the pre-commit hook that installs the commit-msg hook ----------------------------------
def _install_entry():
    import yaml
    cfg = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    return next(h["entry"] for r in cfg["repos"] for h in r["hooks"] if h["id"] == "install-commit-msg-hook")


def test_the_precommit_install_step_works_from_a_linked_worktree(sb):
    """It used to do `cp ... .git/hooks/commit-msg`, which fails when .git is a file."""
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    assert (wt / ".git").is_file()                                   # the case that broke
    hook = sb.shared / ".git" / "hooks" / "commit-msg"
    hook.write_text("#!/bin/sh\nexit 0\n")                            # stale hook, as on a fresh machine
    p = sb.run(["bash", "-c", _install_entry().removeprefix("bash -c ").strip("'")], cwd=wt, env=sb.env_for("emily"), check=False)
    assert p.returncode == 0, p.stderr
    assert hook.read_text() == (wt / "scripts" / "enforce_coauthor.sh").read_text()
    assert os.access(hook, os.X_OK)
    # and it is the shared hook, not a per-worktree copy
    assert not (wt / ".git" / "hooks").exists()


def test_the_precommit_install_step_still_works_in_the_main_checkout(sb):
    sb.new_worktree("emily", "feat/emily-x")
    hook = sb.shared / ".git" / "hooks" / "commit-msg"
    hook.unlink()
    p = sb.run(["bash", "-c", _install_entry().removeprefix("bash -c ").strip("'")], cwd=sb.shared, env=sb.env_for("emily"), check=False)
    assert p.returncode == 0, p.stderr
    assert hook.exists()


# ---- review findings: agent names, GIT_DIR, hook source ----------------------------------------
@pytest.mark.parametrize("agent", ["emily2", "dirk-b", "kim_2"])
def test_agent_names_the_setup_script_accepts_can_commit(sb, agent):
    sb.new_worktree(agent, f"feat/{agent}-x")
    wt = sb.wt(agent)
    assert sb.commit(wt, agent).returncode == 0
    first = agent[0].upper() + agent[1:]
    assert sb.last(wt) == (f"{first} (nf1-swarm) <{agent}@nf1-swarm.bot>",) * 2


def test_an_inherited_GIT_DIR_cannot_redirect_the_identity_write(sb):
    env = {**sb.env_for("emily"), "GIT_DIR": str(sb.shared / ".git"), "GIT_WORK_TREE": str(sb.shared)}
    sb.run(["bash", str(sb.shared / "scripts" / "new_worktree.sh"), "emily", "feat/emily-x"], cwd=sb.shared, env=env)
    clean = sb.env_for("emily")
    wt = sb.wt("emily")
    assert sb.run(["git", "config", "--worktree", "user.email"], cwd=wt, env=clean).stdout.strip() == "emily@nf1-swarm.bot"
    # the shared checkout got no identity of its own
    assert sb.run(["git", "config", "--worktree", "user.email"], cwd=sb.shared, env=clean, check=False).stdout.strip() == ""


WEAK = "#!/usr/bin/env bash\nexit 0\n"


def test_the_installed_hook_is_the_one_next_to_the_script_not_the_base_revisions(sb):
    old = sb.root / "old-hook-tree"
    h = sb.ident_env(*HUMAN)
    env = {**sb.env_for(), **h}
    sb.run(["git", "worktree", "add", "-q", "-b", "old", str(old), "origin/main"], cwd=sb.shared, env=env)
    (old / "scripts" / "enforce_coauthor.sh").write_text(WEAK)
    sb.run(["git", "commit", "-qam", "weak hook"], cwd=old, env=env)
    sb.run(["bash", str(sb.shared / "scripts" / "new_worktree.sh"), "emily", "feat/emily-x", "--base", "old"],
           cwd=sb.shared, env=sb.env_for("emily"))
    hook = sb.shared / ".git" / "hooks" / "commit-msg"
    assert hook.read_text() == (sb.shared / "scripts" / "enforce_coauthor.sh").read_text() != WEAK
    sb.run(["bash", str(sb.shared / "scripts" / "new_worktree.sh"), "--identity-only", "emily", str(old)],
           cwd=sb.shared, env=sb.env_for("emily"))
    assert hook.read_text() != WEAK


def test_a_merge_of_origin_main_needs_the_trailer_in_its_message(sb):
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    assert sb.commit(wt, "emily", msg="task work", name="task.txt").returncode == 0
    # origin/main moves on, so the task branch diverges and a merge commit is needed
    other = sb.root / "other"
    base = {**sb.env_for(), **sb.ident_env(*HUMAN)}
    sb.run(["git", "clone", "-q", str(sb.origin), str(other)], cwd=sb.root, env=base)
    (other / "later.txt").write_text("x\n")
    sb.run(["git", "add", "-A"], cwd=other, env=base)
    sb.run(["git", "commit", "-q", "-m", "later"], cwd=other, env=base)
    sb.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=other, env=base)
    env = sb.env_for("emily")
    sb.run(["git", "fetch", "-q", "origin"], cwd=wt, env=env)
    plain = sb.run(["git", "merge", "origin/main", "--no-edit"], cwd=wt, env=env, check=False)
    assert plain.returncode != 0 and "Co-authored-by" in plain.stderr + plain.stdout
    sb.run(["git", "merge", "--abort"], cwd=wt, env=env, check=False)
    msg = f"Merge origin/main\n\n{TRAILER}"
    sb.run(["git", "merge", "origin/main", "-m", msg], cwd=wt, env=env)
    assert sb.last(wt) == ("Emily (nf1-swarm) <emily@nf1-swarm.bot>",) * 2


def test_a_new_worktree_has_no_upstream_and_a_push_targets_its_own_branch_never_main(sb):
    sb.new_worktree("emily", "feat/emily-x")
    wt = sb.wt("emily")
    env = sb.env_for("emily")
    # no upstream at all (it would be origin/main if the branch tracked its base)
    assert sb.run(["git", "rev-parse", "--abbrev-ref", "@{upstream}"], cwd=wt, env=env, check=False).returncode != 0
    assert sb.run(["git", "config", "--worktree", "push.default"], cwd=wt, env=env).stdout.strip() == "current"
    assert sb.commit(wt, "emily").returncode == 0
    # a BARE push, as an agent might type it, is a dry run here: it must name the branch, not main
    p = sb.run(["git", "push", "--dry-run", "--porcelain", "origin"], cwd=wt, env=env)
    assert "refs/heads/feat/emily-x:refs/heads/feat/emily-x" in p.stdout
    assert "refs/heads/main" not in p.stdout
    # and an actual bare push lands on the branch; main on origin is unchanged
    before = sb.run(["git", "rev-parse", "refs/heads/main"], cwd=sb.origin, env=env).stdout
    sb.run(["git", "push", "-q", "origin"], cwd=wt, env=env)
    assert sb.run(["git", "rev-parse", "refs/heads/main"], cwd=sb.origin, env=env).stdout == before
    assert sb.run(["git", "rev-parse", "--verify", "refs/heads/feat/emily-x"], cwd=sb.origin, env=env, check=False).returncode == 0


def test_the_push_default_is_per_worktree_not_shared(sb):
    sb.new_worktree("emily", "feat/emily-x")
    env = sb.env_for("emily")
    assert sb.run(["git", "config", "--local", "push.default"], cwd=sb.shared, env=env, check=False).stdout.strip() == ""
