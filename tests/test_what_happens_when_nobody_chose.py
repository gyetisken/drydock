"""The two defaults a run gets when the command line said nothing.

Both were wrong on 1 December 2026, and only one of them announced it.

The loud one: `drydock do "..." --repo ...` died before any work with
`TypeError: expected str, bytes or os.PathLike object, not NoneType`.
`--model` had no argparse default, so `args.model` was None;
`survey(model: str = "opus")` carries a default but an explicit None
overrides it, and the None travelled into the argument list handed to
`subprocess.Popen`. Three of the four subcommands that take `--model`
were missing the default and the fourth had it, which is why this was
never seen in the one place that worked.

The quiet one: the stored profile was `balanced`, so a run nobody had
configured took the survey-then-plan path. That was the cautious answer
while `fast` and `balanced` were two architectures. They are one now -
every profile hands the task to a single agent - so a planning call
nobody asked for is just a model call nobody asked for.

Nothing here starts a worker or spends anything: resolution, source and
one parser.
"""

import inspect
import os

import pytest

from drydock import cli, solo
from drydock.policy import BALANCED, DEEP, FAST, of
from drydock.settings import Settings


def _parsed(argv: list[str]):
    """What `main` would hold after parsing, without running anything."""
    parser = _parser()
    args = parser.parse_args(argv)
    if hasattr(args, "model"):
        args.model = args.model or Settings.load().model
    return args


def _parser():
    """A stand-in for `do`'s parser, and an honest note about what that
    does and does not prove.

    `main` builds its parser and runs the command in one function with
    no seam between them, and adding a seam to make this testable would
    be changing the program to suit the test. So this rebuilds the two
    options that matter with the same `add_argument` calls.

    That means these tests prove the resolution rule, not that `main`
    still spells its parser this way. The part this copy cannot see is
    covered by reading `main`'s source above: that the normalisation
    line is there, and that it runs before `args.func`. The pair is what
    closes the hole - neither half would on its own.
    """
    import argparse

    parser = argparse.ArgumentParser(prog="drydock")
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("do")
    d.add_argument("task")
    d.add_argument("--repo", required=True)
    d.add_argument("--model")
    d.add_argument("--profile", choices=["fast", "balanced", "deep"])
    return parser


class TestAModelIsAlwaysResolved:
    """The crash, as the smallest thing that would have caught it."""

    def test_the_flag_still_has_no_argparse_default(self):
        """Not an accident to fix in argparse: four subcommands take the
        flag and three of them had no default, so the fix belongs where
        there is one of it."""
        source = inspect.getsource(cli.main)
        assert "args.model = args.model or Settings.load().model" in source

    def test_main_resolves_it_before_any_command_runs(self):
        """The normalisation sits above `args.func(args)`, so no command
        can be reached with a None in hand."""
        source = inspect.getsource(cli.main)
        assert source.index("args.model = args.model") < source.index(
            "raise SystemExit(args.func(args))"
        )

    def test_nothing_said_means_the_settings_model(self):
        args = _parsed(["do", "a task", "--repo", "."])
        assert args.model == Settings().model
        assert args.model

    def test_what_was_asked_for_wins(self):
        args = _parsed(["do", "a task", "--repo", ".", "--model", "haiku"])
        assert args.model == "haiku"

    def test_the_settings_model_is_a_string_and_not_empty(self):
        """What the crash needed was any non-string reaching Popen. A
        blank one would get past `or` and fail further in."""
        assert isinstance(Settings().model, str)
        assert Settings().model.strip()

    def test_no_station_is_handed_a_bare_args_model(self):
        """The call that died read `model=args.model` with no fallback,
        while its neighbours read `args.model or run.model`. One of
        those shapes is safe now and the other was only ever safe by
        luck, so neither is left depending on it."""
        source = inspect.getsource(cli)
        assert "model=args.model," in source  # still passed through
        # and the parser-level resolution is what makes that safe
        assert "args.model = args.model or" in source


class TestAnUnnamedProfileIsFast:
    def test_the_stored_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "never-written"))
        assert Settings.load().profile == FAST

    @pytest.mark.parametrize("said", ["", None, "   ", "enthusiastic"])
    def test_every_spelling_of_nobody_chose(self, said):
        assert of(said).profile == FAST

    def test_the_office_sends_an_empty_string_for_nobody_chose(self):
        """The office's Start body defaults `profile` to "", which is
        why the fallback and the stored default have to agree. They did
        not: the setting said balanced and so did the fallback, and both
        were the wrong one."""
        from drydock.web import StartJob

        assert StartJob.model_fields["profile"].default == ""
        assert of(StartJob.model_fields["profile"].default).profile == FAST

    def test_the_office_already_had_a_model(self):
        """The office never hit the crash because its own default is a
        string. That is not the fix - it is the reason the fix was only
        needed on one of the two front doors."""
        from drydock.web import StartJob

        assert StartJob.model_fields["model"].default == Settings().model

    @pytest.mark.parametrize("named", [FAST, BALANCED, DEEP])
    def test_naming_one_still_gets_it(self, named):
        assert of(named).profile == named

    def test_the_name_is_still_read_loosely(self):
        assert of("  BALANCED  ").profile == BALANCED


class TestEveryProfileIsOnTheOneAgentPath:
    """The architecture does not vary by profile. It never did after the
    rewrite; the command line was the last place still branching on the
    profile name to decide it."""

    def test_the_gate_is_the_architecture_and_not_the_profile(self):
        source = inspect.getsource(cli._cmd_survey)
        assert "if solo.wanted():" in source
        assert "policy.profile == FAST" not in source

    @pytest.mark.parametrize("named", [FAST, BALANCED, DEEP])
    def test_wanted_does_not_ask_which_profile(self, named, monkeypatch):
        monkeypatch.delenv(solo.BACK, raising=False)
        monkeypatch.delenv("DRYDOCK_PLAN", raising=False)
        assert solo.wanted() is True
        # and the policy for that profile is still the one named
        assert of(named).profile == named

    def test_wanted_takes_no_argument(self):
        """A profile argument is how the two architectures grew back."""
        assert not inspect.signature(solo.wanted).parameters

    def test_the_legacy_path_is_still_reachable(self, monkeypatch):
        monkeypatch.setenv(solo.BACK, "1")
        assert solo.wanted() is False

    def test_the_legacy_path_is_off_unless_asked(self, monkeypatch):
        monkeypatch.delenv(solo.BACK, raising=False)
        assert solo.wanted() is True
        assert solo.BACK not in os.environ

    @pytest.mark.parametrize("named", [FAST, BALANCED, DEEP])
    def test_what_a_profile_still_decides_is_the_allowance(self, named):
        """Changed: how the work is reached. Unchanged: what it may
        spend. If these ever stop differing, the profiles have become
        decoration."""
        policy = of(named)
        assert policy.turns_alone > 0
        assert policy.minutes_alone > 0
        assert policy.corrections >= 0

    def test_deep_still_buys_more_than_fast(self):
        assert of(DEEP).turns_alone > of(FAST).turns_alone
        assert of(DEEP).minutes_alone > of(FAST).minutes_alone
