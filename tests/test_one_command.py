"""`drydock do`, and saying no to bad input before anything is written.

Trying drydock meant three commands and carrying a run id between them.
It also meant that a mistyped path reached the code that starts a worker
and died there with `TypeError: expected str, bytes or os.PathLike
object, not NoneType`, having first written a run record for a job that
could never begin - five junk records from five mistyped paths, measured.

No model is called anywhere in this file.
"""

import argparse
import inspect

import pytest

from drydock import cli, solo
from drydock.cli import Fault, _a_repository, _a_task
from drydock.policy import FAST


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".git").mkdir()
    return tmp_path


class TestItRefusesBadInputInASentence:
    def test_no_repository_named(self):
        with pytest.raises(Fault) as said:
            _a_repository(None)
        assert "--repo" in str(said.value)

    @pytest.mark.parametrize("raw", ["", "   "])
    def test_an_empty_repository(self, raw):
        with pytest.raises(Fault):
            _a_repository(raw)

    def test_a_path_that_is_not_there(self, tmp_path):
        with pytest.raises(Fault) as said:
            _a_repository(str(tmp_path / "nope"))
        assert "nothing at" in str(said.value)

    def test_a_file_rather_than_a_directory(self, tmp_path):
        one = tmp_path / "a.txt"
        one.write_text("x")
        with pytest.raises(Fault) as said:
            _a_repository(str(one))
        assert "not a project directory" in str(said.value)

    def test_a_directory_that_is_not_a_repository(self, tmp_path):
        with pytest.raises(Fault) as said:
            _a_repository(str(tmp_path))
        assert "git repository" in str(said.value)
        # And says what to do about it.
        assert "git -C" in str(said.value)

    def test_a_real_repository_is_returned_resolved(self, project):
        assert _a_repository(str(project)) == project.resolve()

    @pytest.mark.parametrize("raw", [None, "", "   ", "\n\t "])
    def test_no_task(self, raw):
        with pytest.raises(Fault) as said:
            _a_task(raw)
        assert "say what to do" in str(said.value)

    def test_a_task_is_trimmed(self):
        assert _a_task("  fix the total  ") == "fix the total"


class TestNothingIsWrittenForBadInput:
    def test_no_run_record_is_created(self, tmp_path, monkeypatch):
        """The record used to be written before the path was checked,
        so a typo left a run behind that could never be worked."""
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        from drydock.run import runs

        args = argparse.Namespace(repo=str(tmp_path / "nope"), task="x")
        with pytest.raises(Fault):
            cli._cmd_survey(args)
        assert not runs().exists() or not list(runs().glob("*.json"))

    def test_the_check_happens_before_the_run_is_started(self):
        """Order, read off the source: validation above `Run.start`."""
        source = inspect.getsource(cli._cmd_survey)
        assert source.index("_a_repository(") < source.index("Run.start(")
        assert source.index("_a_task(") < source.index("Run.start(")


class TestExpectedAndUnexpectedFailuresReadDifferently:
    def test_a_fault_is_a_sentence_and_not_a_stack(self):
        source = inspect.getsource(cli.main)
        assert "except Fault" in source
        assert "SystemExit(2)" in source

    def test_nothing_else_is_caught(self):
        """A programming error that reads as a polite message is a bug
        nobody can locate, so only Fault is handled."""
        source = inspect.getsource(cli.main)
        assert "except Exception" not in source
        assert "except BaseException" not in source

    def test_a_missing_run_is_a_fault(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        monkeypatch.setattr("drydock.run._used_to_be", lambda: tmp_path / "old")
        with pytest.raises(Fault) as said:
            cli._the_run("99999999-000000")
        assert "no run called" in str(said.value)


class TestOneCommandReusesTheOthers:
    def test_it_calls_survey_and_run_rather_than_a_new_path(self):
        source = inspect.getsource(cli._cmd_do)
        assert "_cmd_survey(args)" in source
        assert "_cmd_run(args)" in source

    def test_it_adds_no_orchestration_of_its_own(self):
        source = inspect.getsource(cli._cmd_do)
        for building in ("Session(", "orchestrate", "ClaudeCodeEngine", "begin("):
            assert building not in source

    def test_it_validates_first(self):
        source = inspect.getsource(cli._cmd_do)
        assert source.index("_a_repository(") < source.index("_cmd_survey(")

    def test_the_subcommand_exists_and_takes_a_task(self, capsys):
        import sys

        with pytest.raises(SystemExit):
            sys.argv = ["drydock", "do", "--help"]
            cli.main()
        said = capsys.readouterr().out
        assert "--repo" in said
        assert "--profile" in said


class TestItSaysWhichPathItIsTaking:
    """One agent is what every profile does, and `do` says so before the
    work starts.

    The accident this guards has reversed twice. It was a `fast` run
    quietly getting a planning call because the stored default was
    `balanced`. Now one agent is the only path and `DRYDOCK_PLANNED=1`
    is the way back, so the accident worth catching is the opposite one:
    somebody who asked for the survey and did not get it, or a line that
    still describes the work as planned when it was not.
    """

    def test_it_says_when_the_risk_floor_raised_it(self, project, monkeypatch, capsys):
        """The one thing that still changes how a run is treated without
        anybody asking. The architecture is the same either way, and the
        message says so."""
        monkeypatch.delenv(solo.BACK, raising=False)
        monkeypatch.setattr(cli, "_cmd_survey", lambda args: 7)
        args = argparse.Namespace(
            repo=str(project),
            task="migrate the users table to the new schema",
            profile="fast",
        )
        assert cli._cmd_do(args) == 7
        said = capsys.readouterr().out
        assert "deep" in said
        assert "One agent either way" in said

    def test_it_says_nothing_when_one_agent_takes_it(
        self, project, monkeypatch, capsys
    ):
        monkeypatch.delenv(solo.BACK, raising=False)
        monkeypatch.delenv(solo.FLAG, raising=False)
        monkeypatch.setattr(cli, "_cmd_survey", lambda args: 7)
        args = argparse.Namespace(repo=str(project), task="fix it", profile="fast")
        cli._cmd_do(args)
        assert "plans the work" not in capsys.readouterr().out

    def test_the_way_back_is_named_when_it_is_what_happened(
        self, project, monkeypatch, capsys
    ):
        """Somebody who set the flag months ago should be told it is why
        their run planned, rather than left to wonder."""
        monkeypatch.setenv(solo.BACK, "1")
        monkeypatch.setattr(cli, "_cmd_survey", lambda args: 7)
        args = argparse.Namespace(repo=str(project), task="fix it", profile="fast")
        cli._cmd_do(args)
        assert solo.BACK in capsys.readouterr().out

    def test_a_raised_task_is_named_as_raised(self, project, monkeypatch, capsys):
        """Risk escalation still decides, and the reason is printed."""
        monkeypatch.delenv(solo.BACK, raising=False)
        monkeypatch.setattr(cli, "_cmd_survey", lambda args: 7)
        args = argparse.Namespace(
            repo=str(project),
            task="migrate the users table to the new schema",
            profile="fast",
        )
        cli._cmd_do(args)
        said = capsys.readouterr().out
        assert "deep" in said
        assert "migration" in said

    def test_the_choice_is_still_made_inside_survey(self):
        """`do` says which path this is. It does not take it: that is
        decided where it always was, so the two entry points cannot
        diverge."""
        assert "solo.wanted(" in inspect.getsource(cli._read_and_plan_in_one)
        assert "_one_agent(" in inspect.getsource(cli._read_and_plan_in_one)
        assert "_one_agent(" not in inspect.getsource(cli._cmd_do)

    def test_one_agent_is_the_default_on_every_profile(self, monkeypatch):
        monkeypatch.delenv(solo.FLAG, raising=False)
        monkeypatch.delenv(solo.BACK, raising=False)
        assert solo.wanted() is True


def test_do_resolves_the_profile_the_way_survey_does():
    assert "at_least(" in inspect.getsource(cli._cmd_do)
    assert "floor_for(" in inspect.getsource(cli._cmd_do)
    assert FAST == "fast"
