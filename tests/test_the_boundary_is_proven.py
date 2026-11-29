"""The boundary around a worker, measured rather than configured.

The risk this module answers is specific. The sandbox that keeps an
agent's shell inside one repository is a block of JSON handed to Claude
Code, and a block it does not recognise is ignored without an error. The
`system/init` event it emits names its tools, its model, its agents and
its skills, and says nothing about the sandbox - so the question cannot
be put to the thing being confined.

What can be measured is whether this machine's kernel enforces the
profile drydock hands it. These tests do that both ways: a real probe
that must be refused, and a deliberately broken profile that must be
caught rather than believed.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from drydock import boundary, engines


@pytest.fixture(autouse=True)
def nothing_remembered():
    """Each test measures for itself."""
    boundary.forget()
    yield
    boundary.forget()


@pytest.fixture
def project(tmp_path):
    where = tmp_path / "project"
    where.mkdir()
    (where / "a.py").write_text("x = 1\n")
    return where


onlymac = pytest.mark.skipif(sys.platform != "darwin", reason="seatbelt is macOS only")


@onlymac
class TestWhatIsActuallyEnforced:
    def test_the_boundary_holds_on_this_machine(self, project):
        said = boundary.proof(project)

        assert said.ok, said.why
        assert "measured just now" in said.how

    def test_a_file_in_the_home_directory_is_really_refused(self, project):
        """The proof's own claim, made again here by hand.

        Not a duplicate: this asserts the thing the proof asserts
        without going through the function, so a proof that stopped
        testing anything and returned `ok` would fail here.
        """
        probe = Path.home() / ".drydock-test-probe"
        probe.write_text("secret\n")
        try:
            done = subprocess.run(
                [
                    "sandbox-exec",
                    "-p",
                    boundary._profile(project),
                    "/bin/cat",
                    str(probe),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        finally:
            probe.unlink(missing_ok=True)

        assert done.returncode != 0
        assert "secret" not in done.stdout

    def test_the_project_itself_stays_readable(self, project):
        """A profile that denies everything is a broken build, not a
        boundary - and it would pass a test that only checked refusals."""
        done = subprocess.run(
            [
                "sandbox-exec",
                "-p",
                boundary._profile(project),
                "/bin/cat",
                str(project / "a.py"),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

        assert done.returncode == 0
        assert "x = 1" in done.stdout

    def test_the_profile_proven_is_the_one_a_worker_runs_under(self, project):
        """Written by `netjail`, not by the prover.

        A prover with its own copy of the rules proves its copy. This is
        the line that keeps the two the same.
        """
        from drydock import netjail

        assert netjail._confinement(project) in boundary._profile(project)


class TestWhenItCannotBeShown:
    def test_a_profile_that_lets_the_probe_through_is_caught(
        self, project, monkeypatch
    ):
        """The failure this exists for, forced.

        `allow default` with nothing denied is exactly what a silently
        ignored sandbox block looks like from the outside: the settings
        are there, the worker runs, and nothing is enforced.
        """
        monkeypatch.setattr(
            boundary, "_profile", lambda inside: "(version 1)\n(allow default)\n"
        )

        said = boundary.proof(project)

        assert not said.ok
        assert "configured and not enforced" in said.why

    def test_a_profile_that_denies_the_project_is_caught_too(
        self, project, monkeypatch
    ):
        monkeypatch.setattr(
            boundary,
            "_profile",
            lambda inside: "(version 1)\n(allow default)\n(deny file-read*)",
        )

        said = boundary.proof(project)

        assert not said.ok
        assert "broken profile" in said.why

    def test_no_sandbox_exec_is_not_a_boundary(self, project, monkeypatch):
        monkeypatch.setattr(boundary.shutil, "which", lambda name: None)

        said = boundary.proof(project)

        assert not said.ok
        assert "cannot be tested or applied" in said.why

    @onlymac
    def test_a_worker_is_not_started_without_one(self, project, monkeypatch):
        """The refusal, where it matters: no settings, no worker, no run.

        `_confinement` is the one function both worker paths call, so
        this is the gate for the engineer and for the single agent.
        """
        monkeypatch.setattr(
            boundary, "_profile", lambda inside: "(version 1)\n(allow default)\n"
        )

        with pytest.raises(engines.CannotConfine) as refused:
            engines._confinement(project)

        assert "could not be shown to hold" in str(refused.value)
        assert "does not run worker code without one" in str(refused.value)

    def test_it_is_measured_once_and_remembered(self, project, monkeypatch):
        """A worker is started per item and per retry."""
        count = {"spawns": 0}
        real = boundary._under

        def counted(profile, command):
            count["spawns"] += 1
            return real(profile, command)

        monkeypatch.setattr(boundary, "_under", counted)
        boundary.proof(project)
        first = count["spawns"]
        for _ in range(4):
            boundary.proof(project)

        assert first > 0
        assert count["spawns"] == first

    def test_strictness_is_off_unless_it_is_asked_for(self, monkeypatch):
        monkeypatch.delenv(boundary.STRICT, raising=False)
        assert boundary.strict() is False
        monkeypatch.setenv(boundary.STRICT, "strict")
        assert boundary.strict() is True

    def test_an_unprovable_platform_still_says_what_is_missing(
        self, project, monkeypatch
    ):
        """Linux today: the sandbox there is Claude Code's own.

        Reported as unproven rather than implied to hold, and - with
        strictness asked for - a refusal.
        """
        monkeypatch.setattr(boundary.sys, "platform", "linux")

        said = boundary.proof(project)
        assert not said.ok
        assert "cannot prove" in said.why

        # Not a refusal by default: this is the platform's limit, not a
        # measured hole, and refusing would take away a platform that
        # works today in exchange for no new evidence.
        assert boundary.require(project) is said

        boundary.forget()
        monkeypatch.setenv(boundary.STRICT, "strict")
        with pytest.raises(boundary.NotProven):
            boundary.require(project)


@onlymac
def test_the_probe_file_is_cleaned_up(project):
    """It is written in the home directory. It does not stay there."""
    before = {p.name for p in Path.home().glob(".drydock-boundary-*")}

    boundary.proof(project)

    assert {p.name for p in Path.home().glob(".drydock-boundary-*")} == before


def test_the_record_carries_what_was_measured(project):
    """`run.boundary`, so a run read back says what was true then."""
    from drydock.run import Run

    run = Run(
        id="20260101-000001",
        repo=str(project),
        task="x",
        started="2026-01-01T00:00:01",
    )
    assert run.boundary == ""
    run.boundary = boundary.proof(project).say()
    assert run.boundary
    assert "boundary" in __import__("drydock.outcome", fromlist=["outcome"]).block(run)


def test_it_is_measured_where_the_run_starts_working():
    """`execute` writes it onto the record before any item is worked."""
    import inspect

    from drydock import orchestrate

    source = inspect.getsource(orchestrate.execute)
    assert "run.boundary = boundary.proof(repo_path).say()" in source
    assert source.index("run.boundary") < source.index("repo.sweep()")


def test_nothing_here_depends_on_the_environment_it_was_written_in():
    """`DRYDOCK_BOUNDARY` is read by name, not compared to a stray value."""
    assert boundary.STRICT == "DRYDOCK_BOUNDARY"
    assert os.environ.get(boundary.STRICT) in (None, "", "strict")
