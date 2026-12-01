"""Accepting a run's work, or throwing it away, against real repositories.

Every test here builds a git repository in a temporary directory and
asks git what happened afterwards. Nothing is mocked: the whole point of
this module is which branch a merge lands on, and a fake `_git` would
agree with whatever the code believed.

The first version of this code resolved the target branch with
`symbolic-ref HEAD` and a clone whose HEAD happened to be a previous
run's branch resolved to it - so accepting would have merged one run's
work onto another run's branch. `test_a_run_is_never_accepted_onto_
another_run` is that bug, and the two beside it are the cases the fix
has to keep working.
"""

import subprocess
from dataclasses import dataclass

import pytest

from drydock import deliver
from drydock.repo import Repo
from drydock.run import Run


def _git(where, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _branches(where) -> set[str]:
    return set(_git(where, "branch", "--format=%(refname:short)").splitlines())


@pytest.fixture
def project(tmp_path):
    """A repository on `main` with one commit, and no remote."""
    where = tmp_path / "project"
    where.mkdir()
    _git(where, "init", "-b", "main")
    _git(where, "config", "user.email", "nobody@example.com")
    _git(where, "config", "user.name", "Nobody")
    (where / "README.md").write_text("a project\n")
    _git(where, "add", ".")
    _git(where, "commit", "-m", "first")
    return where


def _a_run(where, run_id="20260101-000001", task="make the thing work") -> Run:
    """A run record for `where`, anchored at whatever is checked out."""
    return Run(
        id=run_id,
        repo=str(where),
        task=task,
        started="2026-01-01T00:00:01",
        anchor=_git(where, "rev-parse", "HEAD"),
    )


def _work(where, run: Run, path="src.py", body="print('hello')\n") -> None:
    """One commit on the run's branch, as a run leaves it."""
    _git(where, "checkout", "-b", run.branch)
    (where / path).write_text(body)
    _git(where, "add", ".")
    _git(where, "commit", "-m", f"work for {run.id}")
    _git(where, "checkout", "main")


# --- what each would do, before it is done ------------------------------


def test_accepting_names_the_branch_the_commits_and_the_files(project):
    run = _a_run(project)
    _work(project, run)

    plan = deliver.accepting(run)

    assert plan.ok
    assert plan.branch == run.branch
    assert plan.onto == "main"
    assert len(plan.commits) == 1
    assert plan.files == ["src.py"]
    assert str(project) in plan.say()


def test_discarding_says_it_destroys_when_there_are_commits(project):
    run = _a_run(project)
    _work(project, run)

    plan = deliver.discarding(run)

    assert plan.ok
    assert plan.destroys
    assert "main is untouched" in plan.why


def test_a_branch_with_nothing_on_it_is_not_destructive_to_discard(project):
    run = _a_run(project)
    _git(project, "branch", run.branch)

    plan = deliver.discarding(run)

    assert plan.ok
    assert not plan.destroys


def test_nothing_to_merge_is_said_rather_than_merged(project):
    run = _a_run(project)
    _git(project, "branch", run.branch)

    plan = deliver.accepting(run)

    assert not plan.ok
    assert "already has everything" in plan.why


def test_a_branch_that_is_gone_says_so(project):
    run = _a_run(project)

    for plan in (deliver.accepting(run), deliver.discarding(run)):
        assert not plan.ok
        assert "not here any more" in plan.why


def test_a_project_that_moved_away_says_so(project, tmp_path):
    run = _a_run(project)
    run.repo = str(tmp_path / "somewhere-else")

    assert "no longer at" in deliver.accepting(run).why


# --- the bug this module was written for --------------------------------


def test_a_run_is_never_accepted_onto_another_run(project):
    """HEAD on a previous run's branch, and no remote to ask.

    Measured in a real checkout: the target resolved to
    `drydock/20261125-180151`, so accepting would have put one run's work
    on another run's branch. The anchor - the commit the run started
    from - is what makes the ordinary branch findable.
    """
    old = _a_run(project, run_id="20251225-000001")
    _work(project, old, path="old.py")
    # Somebody left the checkout on the old run, which is what a clone
    # used for a sequence of runs actually looks like.
    _git(project, "checkout", old.branch)

    run = _a_run(project, run_id="20260101-000001")
    _work(project, run)
    _git(project, "checkout", old.branch)

    plan = deliver.accepting(run)

    assert plan.onto == "main"
    assert not plan.onto.startswith(deliver.MINE)


def test_the_remote_s_head_is_preferred_when_there_is_one(project, tmp_path):
    """A clone: `origin/HEAD` answers it, whatever is checked out."""
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", "--quiet", str(project), str(clone)],
        capture_output=True,
        check=True,
    )
    _git(clone, "config", "user.email", "nobody@example.com")
    _git(clone, "config", "user.name", "Nobody")
    run = _a_run(clone)
    _work(clone, run)
    _git(clone, "checkout", run.branch)

    assert deliver.accepting(run).onto == "main"


def test_nowhere_ordinary_to_deliver_onto_is_a_refusal(project):
    """Every branch is one this program made, so there is no answer.

    A refusal rather than a guess. The alternative - picking the oldest
    drydock branch, or creating `main` - is this program deciding where
    somebody's work goes, which is the thing it must not do.
    """
    run = _a_run(project)
    _work(project, run)
    _git(project, "checkout", run.branch)
    _git(project, "branch", "-D", "main")

    plan = deliver.accepting(run)

    assert not plan.ok
    assert "no ordinary branch" in plan.why
    # And nothing was merged or deleted on the way to saying so.
    assert _branches(project) == {run.branch}


# --- accepting ----------------------------------------------------------


def test_accepting_puts_the_work_on_main_and_keeps_the_branch(project):
    run = _a_run(project)
    _work(project, run)

    ok, said = deliver.accept(run)

    assert ok, said
    assert _git(project, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert (project / "src.py").exists()
    # Kept on purpose: accepting is not deleting, and `discard` is the
    # command that removes it.
    assert run.branch in _branches(project)
    assert "merge" in _git(project, "log", "-1", "--format=%s").lower() or run.id in (
        _git(project, "log", "-1", "--format=%s")
    )


def test_accepting_leaves_a_merge_commit_naming_the_run(project):
    run = _a_run(project)
    _work(project, run)

    assert deliver.accept(run)[0]
    top = _git(project, "log", "-1", "--format=%s")
    assert run.id in top
    # --no-ff, so the run is one readable thing rather than commits that
    # arrived from nowhere.
    assert len(_git(project, "log", "-1", "--format=%P").split()) == 2


def test_a_task_with_a_quote_in_it_still_merges(project):
    """The command goes through `shlex.split`.

    A task quoting something - and one did, quoting a truncated total as
    `USD 2,510~` - put a double quote inside the merge message, which
    either closed the string early or raised `ValueError: No closing
    quotation`. The run id has to survive it, because `standing` looks
    for the id in the merge message afterwards.
    """
    run = _a_run(project, task="the total reads \"USD 2,510~\" and '$2510.~'; fix it")
    _work(project, run)

    ok, said = deliver.accept(run)

    assert ok, said
    top = _git(project, "log", "-1", "--format=%s")
    assert run.id in top
    assert '"' not in top
    assert deliver.standing(run).state == deliver.ACCEPTED


def test_accepting_refuses_while_there_are_uncommitted_changes(project):
    run = _a_run(project)
    _work(project, run)
    (project / "README.md").write_text("somebody was in the middle of something\n")

    ok, said = deliver.accept(run)

    assert not ok
    assert "uncommitted changes" in said
    # Their work is still theirs, and nothing was merged on top of it.
    assert "somebody was in the middle" in (project / "README.md").read_text()
    assert not (project / "src.py").exists()


def test_a_merge_that_will_not_go_through_changes_nothing(project):
    """A conflict, and afterwards: same branch, clean tree, no merge in
    progress."""
    run = _a_run(project)
    _work(project, run, path="README.md", body="the run's idea\n")
    (project / "README.md").write_text("somebody else's idea\n")
    _git(project, "commit", "-am", "on main")
    was = _git(project, "rev-parse", "HEAD")

    ok, said = deliver.accept(run)

    assert not ok
    assert "nothing changed" in said
    assert _git(project, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(project, "rev-parse", "HEAD") == was
    assert _git(project, "status", "--porcelain") == ""
    assert not (project / ".git" / "MERGE_HEAD").exists()


def test_accepting_does_not_touch_the_remote(project, tmp_path):
    """No push, ever, and this is the test that would catch one."""
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", "--quiet", str(project), str(clone)],
        capture_output=True,
        check=True,
    )
    _git(clone, "config", "user.email", "nobody@example.com")
    _git(clone, "config", "user.name", "Nobody")
    run = _a_run(clone)
    _work(clone, run)
    before = _git(project, "rev-parse", "main")

    assert deliver.accept(run)[0]

    assert _git(project, "rev-parse", "main") == before
    assert run.branch not in _branches(project)


# --- discarding ---------------------------------------------------------


def test_discarding_deletes_the_branch_and_nothing_else(project):
    run = _a_run(project)
    _work(project, run)
    before = _git(project, "rev-parse", "main")

    ok, said = deliver.discard(run)

    assert ok, said
    assert run.branch not in _branches(project)
    assert "main" in _branches(project)
    assert _git(project, "rev-parse", "main") == before
    assert not (project / "src.py").exists()


def test_discarding_the_branch_you_are_standing_on_leaves_you_on_main(project):
    run = _a_run(project)
    _work(project, run)
    _git(project, "checkout", run.branch)

    ok, said = deliver.discard(run)

    assert ok, said
    assert _git(project, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert run.branch not in _branches(project)


def test_discarding_twice_says_the_branch_is_gone(project):
    run = _a_run(project)
    _work(project, run)

    assert deliver.discard(run)[0]
    ok, said = deliver.discard(run)

    assert not ok
    assert "not here any more" in said


def test_a_run_stacked_on_an_unaccepted_run_still_finds_main(project):
    """No ordinary branch holds this run's starting commit.

    It began on top of an earlier run nobody accepted, so `--contains`
    on the anchor names only drydock branches. The answer is the
    ordinary branch the work forked from most recently, which is still
    `main` - and never the earlier run.
    """
    old = _a_run(project, run_id="20251225-000001")
    _work(project, old, path="old.py")
    _git(project, "checkout", old.branch)

    run = _a_run(project, run_id="20260101-000001")  # anchored on old's tip
    _work(project, run)
    _git(project, "checkout", old.branch)

    plan = deliver.accepting(run)

    assert plan.ok
    assert plan.onto == "main"


def test_the_closest_fork_wins_when_several_branches_could_be_it(project):
    """Two ordinary branches, and the work came off one of them."""
    _git(project, "checkout", "-b", "release")
    (project / "release.py").write_text("older\n")
    _git(project, "add", ".")
    _git(project, "commit", "-m", "on release")
    _git(project, "checkout", "main")
    (project / "later.py").write_text("newer\n")
    _git(project, "add", ".")
    _git(project, "commit", "-m", "on main")

    run = _a_run(project)
    _work(project, run)
    # Standing on the run's own branch, so neither of the first two
    # answers applies and the fork distance decides it.
    _git(project, "checkout", run.branch)

    assert deliver.accepting(run).onto == "main"


# --- the two commands ---------------------------------------------------


class TestTheCommands:
    """`drydock accept` and `drydock discard`, with the asking in place."""

    @pytest.fixture
    def saved(self, project, tmp_path, monkeypatch):
        """A run on disk, with one commit on its branch."""
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        monkeypatch.setattr("drydock.run._used_to_be", lambda: tmp_path / "old")
        run = _a_run(project)
        _work(project, run)
        run.save()
        return run

    def _args(self, **kw):
        import argparse

        return argparse.Namespace(**{"run": None, "yes": False, **kw})

    def test_nothing_happens_without_an_answer(self, saved, project, capsys):
        """No terminal and no `--yes` is a refusal, not a yes.

        The case that matters: a script, a cron entry, an agent calling
        the command line. Both of these change a branch nobody asked to
        be changed.
        """
        from drydock import cli

        assert cli._cmd_accept(self._args()) == 1
        said = capsys.readouterr().out
        assert "nobody here to ask" in said
        # Printed first, so whoever reads the log knows what was refused.
        assert "merge drydock/" in said
        assert _git(project, "rev-parse", "--abbrev-ref", "HEAD") == "main"
        assert not (project / "src.py").exists()

    def test_discard_without_an_answer_keeps_the_branch(self, saved, project, capsys):
        from drydock import cli

        assert cli._cmd_discard(self._args()) == 1
        assert "not anywhere else" in capsys.readouterr().out
        assert saved.branch in _branches(project)

    def test_yes_means_it(self, saved, project, capsys):
        from drydock import cli

        assert cli._cmd_accept(self._args(yes=True)) == 0
        assert "--yes was passed" in capsys.readouterr().out
        assert (project / "src.py").exists()

    def test_declining_at_the_prompt_changes_nothing(
        self, saved, project, monkeypatch, capsys
    ):
        from drydock import cli

        monkeypatch.setattr("sys.stdin.isatty", lambda: True)
        monkeypatch.setattr("builtins.input", lambda _: "n")

        assert cli._cmd_discard(self._args()) == 1
        assert saved.branch in _branches(project)

    def test_agreeing_at_the_prompt_does_it(self, saved, project, monkeypatch, capsys):
        from drydock import cli

        monkeypatch.setattr("sys.stdin.isatty", lambda: True)
        monkeypatch.setattr("builtins.input", lambda _: "y")

        assert cli._cmd_discard(self._args()) == 0
        assert saved.branch not in _branches(project)

    def test_a_refusal_is_printed_and_nothing_is_asked(
        self, saved, project, monkeypatch, capsys
    ):
        """A plan that cannot go ahead never reaches the question."""
        from drydock import cli

        monkeypatch.setattr("sys.stdin.isatty", lambda: True)
        monkeypatch.setattr("builtins.input", lambda _: pytest.fail("it asked anyway"))
        (project / "README.md").write_text("in the middle of something\n")

        assert cli._cmd_accept(self._args()) == 1
        assert "uncommitted changes" in capsys.readouterr().out


# --- a branch this program did not name --------------------------------
#
# Delivery was only ever pointed at `drydock/<id>`, and that name is what
# kept `_default_branch` off it: branches starting with `drydock/` are
# skipped, so the checked-out work branch was never offered as its own
# target. Pointed at a branch called anything else - a person's own, or
# one handed over as a fixture - the checkout answered with the work
# branch, `onto` came back equal to `branch`, and `standing` read that as
# the work being home and said `accepted`. Measured on a real repository,
# before the fix:
#
#     DURUM    accepted | fix/waiters-hang... -> fix/waiters-hang...
#              fix/waiters-hang... already has everything on fix/waiters-hang...
#     KABUL    ok = False, this run's work is already on fix/waiters-hang...
#
# Nothing had been merged. The top of deliver.py says the one thing this
# program must never get wrong is saying work is on somebody's branch
# when it is not, and this was it.


@dataclass
class _Delivering:
    """Everything `deliver` reads, and nothing else.

    `Run.branch` is a read-only property returning `drydock/<id>`, so a
    Run cannot name an ordinary branch and this case cannot be written
    with one. That property is also why the bug below stayed hidden: in
    the product the work branch always started with `drydock/`, which
    `_default_branch` skips by name.
    """

    repo: str
    branch: str
    id: str = "20260101-000001"
    task: str = "make the thing work"
    anchor: str = ""
    plan: object = None


def _delivering(where, branch: str) -> _Delivering:
    return _Delivering(
        repo=str(where), branch=branch, anchor=_git(where, "rev-parse", "HEAD")
    )


class TestABranchThisProgramDidNotName:
    @pytest.fixture
    def on_an_ordinary_branch(self, project):
        """Work committed on `fix/a-thing`, with that branch checked out."""
        run = _delivering(project, "fix/a-thing")
        _git(project, "checkout", "-b", run.branch)
        (project / "fix.py").write_text("print('fixed')\n")
        _git(project, "add", ".")
        _git(project, "commit", "-m", "fix the thing")
        return project, run

    def test_the_target_is_never_the_branch_itself(self, on_an_ordinary_branch):
        project, run = on_an_ordinary_branch
        assert deliver._default_branch(Repo(project), run) == "main"

    def test_the_work_is_waiting_and_not_accepted(self, on_an_ordinary_branch):
        _, run = on_an_ordinary_branch
        where = deliver.standing(run)
        assert where.state == "waiting"
        assert where.onto == "main"
        assert "not on main yet" in where.why

    def test_accepting_plans_a_real_merge(self, on_an_ordinary_branch):
        _, run = on_an_ordinary_branch
        plan = deliver.accepting(run)
        assert plan.ok, plan.why
        assert plan.onto == "main"
        assert plan.branch == "fix/a-thing"
        assert any("fix the thing" in line for line in plan.commits)
        assert plan.files == ["fix.py"]

    def test_discarding_says_what_it_destroys_and_what_it_does_not(
        self, on_an_ordinary_branch
    ):
        _, run = on_an_ordinary_branch
        plan = deliver.discarding(run)
        assert plan.ok, plan.why
        assert plan.destroys is True
        assert "main is untouched" in plan.why

    def test_accepting_puts_it_on_main_and_leaves_main_s_history_alone(
        self, on_an_ordinary_branch
    ):
        project, run = on_an_ordinary_branch
        before = _git(project, "rev-parse", "main")
        done, why = deliver.accept(run)
        assert done, why
        assert "fix.py" in _git(project, "ls-tree", "--name-only", "main")
        # The first commit is still main's ancestor: nothing was rewritten.
        assert before in _git(project, "rev-list", "main")
        assert "fix/a-thing" in _branches(project)

    def test_a_drydock_named_branch_still_resolves_the_same_way(self, project):
        """The case that already worked, kept working."""
        run = _a_run(project)
        _work(project, run)
        _git(project, "checkout", run.branch)
        assert deliver._default_branch(Repo(project), run) == "main"
        assert deliver.standing(run).state == "waiting"
