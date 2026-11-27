"""The experimental path: the task goes to one worker, nothing plans it first.

Measured on bench-report, run 20261125-180151: `start` spent 253 seconds
and $1.01 writing a one-item plan, and the engineer then made 35 Read
calls over the 17 files that plan had already named. Forty per cent of
the wall clock, for facts that were derived again immediately
afterwards.

So this path asks nobody anything before the work. What these tests
check is that it asks nobody anything - that the plan is arithmetic -
and that everything which makes the output believable is still in front
of the result: the verifier, the inspector, the commit and the revert,
the risk floor, the budget, and the confinement.

Deterministic: no model is called anywhere in this file.
"""

import inspect
from pathlib import Path

import pytest

from drydock import cli, orchestrate, session, solo
from drydock.detect import Toolchain
from drydock.policy import DEEP, FAST, at_least, floor_for, of


def _code(module) -> str:
    """A module's source with its docstrings taken out.

    These tests assert that certain words do not appear. The prose in
    this project explains what was measured, so it says `engineer` and
    `FAST` while the code touches neither - and a test that cannot tell
    the two apart measures the writing rather than the program.
    """
    import ast

    tree = ast.parse(inspect.getsource(module))
    docs = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and id(node) in docs:
            node.value = ""
    return ast.unparse(tree)


TASK = (
    "The report builder reads its configuration from three places and they "
    "disagree. Consolidate them into one source of truth, keep every "
    "existing report byte-identical, and prove it."
)

PYTHON = Toolchain(
    build_tool="uv",
    language="Python",
    test_command="uv run pytest -q",
    build_command="uv sync --frozen",
    source_glob="src/**/*.py",
    test_glob="tests/**/*.py",
)
NO_TESTS = Toolchain(
    build_tool="uv",
    language="Python",
    test_command="",
    build_command="uv sync --frozen",
    source_glob="src/**/*.py",
    test_glob="tests/**/*.py",
)


class TestItIsOffUnlessAskedFor:
    def test_off_by_default(self, monkeypatch):
        monkeypatch.delenv(solo.FLAG, raising=False)
        assert solo.wanted() is False

    @pytest.mark.parametrize("value", ["", "0", "true", "yes", "2"])
    def test_only_the_one_value_turns_it_on(self, monkeypatch, value):
        """Anything other than `1` is off. A flag that is on for `0` is a
        flag somebody turns on by accident."""
        monkeypatch.setenv(solo.FLAG, value)
        assert solo.wanted() is False

    def test_one_turns_it_on(self, monkeypatch):
        monkeypatch.setenv(solo.FLAG, "1")
        assert solo.wanted() is True

    def test_the_existing_path_is_still_there(self):
        """The fallback is the point of a flag. If this import went, the
        flag would be a migration rather than an experiment."""
        source = inspect.getsource(cli._read_and_plan_in_one)
        assert "from .start import begin" in source
        assert "begin(" in source


class TestThePlanIsArithmetic:
    def test_no_model_is_called(self):
        """The whole claim. If anything in here reached an engine, the
        path would be the thing it replaces.

        The code, not the docstring: the docstring says the words
        `engineer` and `FAST` because it explains what was measured."""
        source = _code(solo)
        for reaching in (
            "structured(",
            ".work(",
            "Agent(",
            "engine=",
            "begin(",
            "survey(",
            "import start",
            "import planner",
            "import analyst",
            "import engines",
        ):
            assert reaching not in source, f"solo reaches {reaching}"

    def test_exactly_one_item(self):
        plan = solo.one_item(TASK, PYTHON)
        assert len(plan.items) == 1

    def test_the_item_carries_the_task_word_for_word(self):
        """Not a restatement. A restatement is a decision somebody made
        without reading the repository, which is the thing being removed."""
        plan = solo.one_item(TASK, PYTHON)
        assert plan.items[0].plain == TASK

    def test_the_title_is_one_line_and_fits(self):
        plan = solo.one_item(TASK, PYTHON)
        title = plan.items[0].title
        assert "\n" not in title
        assert len(title) <= solo.TITLE + 3

    def test_a_short_task_is_not_cut(self):
        plan = solo.one_item("Fix the login redirect", PYTHON)
        assert plan.items[0].title == "Fix the login redirect"

    def test_an_empty_task_still_makes_a_valid_plan(self):
        plan = solo.one_item("   ", PYTHON)
        assert plan.items[0].title
        assert len(plan.items) == 1

    def test_it_verifies_with_tests_when_the_project_has_them(self):
        assert solo.one_item(TASK, PYTHON).items[0].verify_with == "tests"

    def test_and_with_the_build_when_it_does_not(self):
        assert solo.one_item(TASK, NO_TESTS).items[0].verify_with == "build"

    def test_it_names_no_files(self):
        """A planner names the files it expects; nobody has looked here,
        so a list would be this function's guess rather than anyone's
        reading."""
        assert solo.one_item(TASK, PYTHON).items[0].files == []

    def test_it_does_not_decide_whether_anybody_should_look(self):
        assert solo.one_item(TASK, PYTHON).items[0].worth_looking_at is None

    def test_it_never_says_tests_may_be_removed(self):
        assert solo.one_item(TASK, PYTHON).items[0].removes_tests is False


class TestNothingIsForcedIntoSeveralPieces:
    @pytest.mark.parametrize(
        "task",
        [
            "Fix one typo in the README",
            TASK,
            "Rewrite the whole billing subsystem and migrate every customer",
        ],
    )
    def test_one_item_whatever_was_asked(self, task):
        assert len(solo.one_item(task, PYTHON).items) == 1


class TestTheGatesAreUntouched:
    def test_the_verifier_and_the_inspector_still_run_per_item(self):
        source = inspect.getsource(orchestrate)
        assert "verify(" in source
        assert "look(" in source

    def test_this_path_changed_nothing_in_the_orchestrator(self):
        """It hands the orchestrator an item. If it had to teach the
        orchestrator a new shape, it would be a second path rather than
        a different way of filling the first."""
        assert "solo" not in inspect.getsource(orchestrate)

    def test_the_item_is_a_real_item(self):
        """Everything downstream is typed against Item, so a plan that
        validates is a plan the existing machinery can work."""
        from drydock.models import Item, Plan

        plan = solo.one_item(TASK, PYTHON)
        assert isinstance(plan, Plan)
        assert isinstance(plan.items[0], Item)
        # Round-trips through the record the same way a planned one does.
        assert Plan.model_validate(plan.model_dump()).items[0].plain == TASK


class TestRiskEscalationStillDecidesFirst:
    @pytest.mark.parametrize(
        "task",
        [
            "Migrate the users table to the new schema",
            "Change who is allowed in by rewriting the permission checks",
            "Take a payment with the new checkout",
            "Delete the rows for every customer who asked to be forgotten",
        ],
    )
    def test_risky_work_is_still_raised_out_of_fast(self, task, monkeypatch):
        """The flag chooses how a run is planned. It does not choose how
        much ceremony the work gets, and a task that names a migration
        is not allowed onto the cheap path by turning an experiment on."""
        monkeypatch.setenv(solo.FLAG, "1")
        raised = floor_for(task)
        assert raised
        assert at_least(of(FAST), raised.floor).profile == DEEP

    def test_and_the_flag_does_not_touch_the_policy(self):
        """It builds a plan. Which profile that plan is worked under is
        decided before it, by `floor_for` and `at_least`, and nothing
        here can reach them."""
        source = _code(solo)
        for deciding in ("policy", "Policy", "at_least", "floor_for", "profile"):
            assert deciding not in source, f"solo touches {deciding}"


class TestTheCommandLineAndTheOfficeAgree:
    def test_both_build_the_plan_with_the_same_function(self):
        """Two callers, one function. The way these drift is each
        growing its own idea of what a one-item plan is."""
        assert "solo.one_item(" in inspect.getsource(cli._one_agent)
        assert "solo.one_item(" in inspect.getsource(session.Session._one_agent)

    def test_both_check_the_same_flag(self):
        assert "solo.wanted()" in inspect.getsource(cli._read_and_plan_in_one)
        assert "solo.wanted()" in inspect.getsource(session.Session._work)

    def test_both_write_an_inventory_from_the_detector(self):
        """Not from a model. The counts are a file count and the
        toolchain is what `detect` already measured."""
        for source in (
            inspect.getsource(cli._one_agent),
            inspect.getsource(session.Session._one_agent),
        ):
            assert "from .detect import count" in source
            assert "findings=[]" in source

    def test_neither_claims_anything_was_read(self):
        """An empty findings list is not the same as a finding that the
        repository is fine, and saying nothing is the honest answer when
        nobody was asked to read it."""
        for source in (
            inspect.getsource(cli._one_agent),
            inspect.getsource(session.Session._one_agent),
        ):
            assert "risks=[]" in source


class TestTheFlagIsTheOnlyThingThatChanges:
    def test_the_office_falls_through_to_the_existing_path(self):
        """The flag is asked first and the old call is still below it."""
        source = inspect.getsource(session.Session._work)
        assert "self._begin_it(" in source
        assert source.index("solo.wanted()") < source.index("self._begin_it(")

    def test_the_command_line_falls_through_too(self):
        source = inspect.getsource(cli._read_and_plan_in_one)
        assert "started, usage = begin(" in source
        assert source.index("solo.wanted()") < source.index("started, usage = begin(")

    def test_no_new_dependency(self):
        source = Path("src/drydock/solo.py").read_text()
        imports = [
            line
            for line in source.splitlines()
            if line.startswith(("import ", "from "))
        ]
        assert imports == [
            "import os",
            "from .detect import Toolchain",
            "from .models import Item, Plan",
        ]
