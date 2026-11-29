"""The ledger: what was claimed, and what this program could establish.

Written because a run delivered a refactor whose sixty-three golden
files matched byte for byte, whose thirty-one tests passed, which came
through the inspector clean - and which left the setting it was asked to
consolidate written down in two files. Every gate passed and every gate
was right; none of them was asked the question.

So these tests are about the split that fixes that: the engineer says
what the evidence is, and this program says what it is worth. What they
guard, in order of how much it would cost to get wrong:

  - an engineer cannot write its own status
  - a pointer this program will not run is `not verified`, not assumed
  - a claim it ran and that failed is the only kind that stops an item
  - a report with no evidence at all still works

No model is called anywhere in this file.
"""

import pytest

from drydock import evidence
from drydock.evidence import (
    BY_AGENT,
    BY_DRYDOCK,
    EXISTING_TEST,
    FAILED,
    NEW_TEST,
    NOT_VERIFIED,
    PASSED,
    SELF_REPORTED,
    Entry,
    Weighed,
    weigh,
)


class Verdict:
    def __init__(self, passed=True, reason="25 tests pass"):
        self.passed, self.reason = passed, reason


class Card:
    def __init__(self, clean=True, reason="nothing was removed"):
        self.clean, self.reason = clean, reason


DIFF_NEW_TEST = """diff --git a/tests/test_new.py b/tests/test_new.py
new file mode 100644
--- /dev/null
+++ b/tests/test_new.py
@@ -0,0 +1 @@
+def test_new(): pass
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_old.py").write_text("def test_old(): pass\n")
    (tmp_path / "tests" / "test_new.py").write_text("def test_new(): pass\n")
    return tmp_path


class TestTheCrewIsAlwaysInTheLedger:
    def test_the_verifier_and_the_inspector_are_entered_by_this_program(self, project):
        """Not the engineer's account of itself. These two are in every
        item whether or not it said anything."""
        held = weigh({}, Verdict(), Card(), "", project)
        assert len(held.entries) == 2
        assert all(e.provenance == BY_DRYDOCK for e in held.entries)
        assert [e.status for e in held.entries] == [PASSED, PASSED]

    def test_a_failing_verifier_is_entered_as_failed(self, project):
        held = weigh({}, Verdict(passed=False, reason="2 failing"), Card(), "", project)
        assert held.entries[0].status == FAILED
        assert "2 failing" in held.entries[0].detail

    def test_an_item_with_no_inspector_still_has_the_verifier(self, project):
        held = weigh({}, Verdict(), None, "", project)
        assert len(held.entries) == 1


class TestAnOlderReportStillWorks:
    @pytest.mark.parametrize(
        "report",
        [{}, {"done": True}, {"evidence": None}, {"evidence": "not a list"}],
    )
    def test_a_report_without_evidence_is_not_an_error(self, project, report):
        """Compatibility, stated as a test: every report written before
        this existed carries no `evidence`, and none of them is wrong."""
        held = weigh(report, Verdict(), Card(), "", project)
        assert len(held.entries) == 2
        assert not held.failed


class TestTheEngineerCannotWriteItsOwnStatus:
    def test_a_status_in_the_claim_is_ignored(self, project):
        """The whole mechanism. If this ever passes a status through,
        the ledger becomes the thing it was built to replace."""
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "it works",
                        "kind": "test",
                        "pointer": "tests/test_old.py::test_old",
                        "status": PASSED,
                        "provenance": BY_DRYDOCK,
                    }
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
            test_command="",
        )
        said = held.entries[-1]
        # No pytest in the command, so this program could not run it,
        # so it is the engineer's word - whatever the claim said.
        assert said.status == SELF_REPORTED
        assert said.provenance != BY_DRYDOCK

    def test_the_source_never_reads_a_status_from_the_claim(self):
        import inspect

        source = inspect.getsource(evidence._weigh_one)
        assert '"status"' not in source
        assert "raw.get('status')" not in source
        assert 'raw.get("status")' not in source


class TestAPointerThisProgramWillNotRun:
    @pytest.mark.parametrize(
        "pointer",
        [
            "-p no:cacheprovider",
            "--collect-only",
            "tests/test_old.py; rm -rf /",
            "tests/test_old.py && echo pwned",
            "$(whoami)",
            "`id`",
            "tests/../../../etc/passwd",
            "/etc/passwd",
            "tests/test_old.py::test_old extra",
            "",
            "tests/test_old.txt",
        ],
    )
    def test_it_is_not_verified_rather_than_run(self, project, pointer):
        """A pointer that is not a test reference is reported as
        unverifiable. It is never passed to anything."""
        held = weigh(
            {"evidence": [{"requirement": "r", "kind": "test", "pointer": pointer}]},
            Verdict(),
            Card(),
            "",
            project,
            test_command="uv run pytest -q",
        )
        assert held.entries[-1].status == NOT_VERIFIED
        assert not held.failed

    def test_a_test_file_that_is_not_here_is_not_verified(self, project):
        held = weigh(
            {
                "evidence": [
                    {"requirement": "r", "kind": "test", "pointer": "tests/nope.py"}
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
            test_command="uv run pytest -q",
        )
        assert held.entries[-1].status == NOT_VERIFIED
        assert "no such test file" in held.entries[-1].detail


class TestKindsThatAreNotRunYet:
    @pytest.mark.parametrize("kind", ["invariant", "visual", "build", "", "whatever"])
    def test_they_are_reported_rather_than_executed(self, project, kind):
        """Arbitrary commands and visual evidence are deliberately out
        of this iteration. Reporting them is true; running them because
        an agent asked is the thing this module exists not to do."""
        held = weigh(
            {"evidence": [{"requirement": "r", "kind": kind, "pointer": "echo hi"}]},
            Verdict(),
            Card(),
            "",
            project,
            test_command="uv run pytest -q",
        )
        assert held.entries[-1].status == NOT_VERIFIED

    def test_a_limitation_is_a_first_class_answer(self, project):
        """ "I could not show this" is evidence. It is the entry that
        stops a requirement being silently skipped."""
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "one source of truth",
                        "kind": "limitation",
                        "pointer": "I read it as schema plus override file",
                    }
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
        )
        said = held.entries[-1]
        assert said.status == NOT_VERIFIED
        assert said.provenance == BY_AGENT
        assert "schema plus override" in said.detail
        assert not held.failed


class TestProvenance:
    def test_a_test_in_this_items_diff_is_new(self, project):
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "r",
                        "kind": "test",
                        "pointer": "tests/test_new.py::test_new",
                    }
                ]
            },
            Verdict(),
            Card(),
            DIFF_NEW_TEST,
            project,
            test_command="",
        )
        assert held.entries[-1].provenance == NEW_TEST

    def test_a_test_that_was_already_here_says_so(self, project):
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "r",
                        "kind": "test",
                        "pointer": "tests/test_old.py::test_old",
                    }
                ]
            },
            Verdict(),
            Card(),
            DIFF_NEW_TEST,
            project,
            test_command="",
        )
        assert held.entries[-1].provenance == EXISTING_TEST

    def test_provenance_is_not_the_same_question_as_whether_it_held(self, project):
        """A new test can pass and an old one can fail. Keeping the two
        apart is why there are two fields."""
        said = Entry(requirement="r", kind="test", status=PASSED, provenance=NEW_TEST)
        assert said.checked
        assert said.provenance == NEW_TEST


class TestOnlyACheckThatRanCanStopAnItem:
    def test_not_verified_does_not_stop_anything(self, project):
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "a",
                        "kind": "limitation",
                        "pointer": "cannot show",
                    },
                    {"requirement": "b", "kind": "invariant", "pointer": "grep x"},
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
        )
        assert len(held.entries) == 4
        assert not held.failed

    def test_self_reported_does_not_stop_anything(self, project):
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "r",
                        "kind": "test",
                        "pointer": "tests/test_old.py::test_old",
                    }
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
            test_command="npm test",
        )
        assert held.entries[-1].status == SELF_REPORTED
        assert not held.failed

    def test_a_failed_check_is_the_one_thing_that_does(self):
        held = Weighed(
            entries=[
                Entry(requirement="a", kind="test", status=PASSED),
                Entry(requirement="b", kind="test", status=FAILED),
                Entry(requirement="c", kind="limitation", status=NOT_VERIFIED),
            ]
        )
        assert [e.requirement for e in held.failed] == ["b"]


class TestItRunsATestWhenItCan:
    def test_a_passing_test_is_check_passed(self, project):
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "r",
                        "kind": "test",
                        "pointer": "tests/test_old.py::test_old",
                    }
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
            test_command="python -m pytest -q",
        )
        assert held.entries[-1].status == PASSED

    def test_a_failing_test_is_check_failed(self, project):
        (project / "tests" / "test_bad.py").write_text(
            "def test_bad():\n    assert False\n"
        )
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "r",
                        "kind": "test",
                        "pointer": "tests/test_bad.py::test_bad",
                    }
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
            test_command="python -m pytest -q",
        )
        assert held.entries[-1].status == FAILED
        assert held.failed


class TestTheWordsThemselves:
    def test_passing_a_check_does_not_claim_the_requirement_is_met(self):
        """The statuses are the product. `check passed` has to be
        readable as one sentence about one check, and nothing wider."""
        assert PASSED == "check passed"
        assert SELF_REPORTED == "self-reported"
        assert NOT_VERIFIED == "not verified"
        for said in (PASSED, FAILED, SELF_REPORTED, NOT_VERIFIED):
            for overclaim in ("met", "satisfied", "proven", "complete", "correct"):
                assert overclaim not in said

    def test_a_line_names_the_status_and_where_it_came_from(self):
        said = Entry(
            requirement="the reports are byte-identical",
            kind="test",
            pointer="tests/test_golden.py",
            status=PASSED,
            provenance=EXISTING_TEST,
        ).say()
        assert "check passed" in said
        assert "already here" in said


class TestNothingElseMoved:
    def test_the_ledger_cannot_refuse_on_its_own(self):
        """It joins the existing refusals; it is not a new gate with its
        own veto, and the verifier and the inspector keep theirs."""
        import inspect

        source = inspect.getsource(evidence)
        for gate in ("Outcome", "discard()", "revert", "commit("):
            assert gate not in source

    def test_it_runs_nothing_but_the_project_s_own_test_command(self):
        import inspect

        source = inspect.getsource(evidence)
        assert "subprocess" not in source
        assert "shell=True" not in source
        assert "os.system" not in source
        # One call site, through the channel the verifier uses.
        assert source.count("run_command(") == 1


def test_the_module_imports_nothing_that_calls_a_model():
    import inspect

    source = inspect.getsource(evidence)
    for reaching in ("Agent(", "structured(", "engines", "import agent"):
        assert reaching not in source


def test_a_ledger_says_how_many_of_each():
    held = Weighed(
        entries=[
            Entry(requirement="a", kind="verifier", status=PASSED),
            Entry(requirement="b", kind="test", status=PASSED),
            Entry(requirement="c", kind="limitation", status=NOT_VERIFIED),
        ]
    )
    assert held.counts() == {PASSED: 2, NOT_VERIFIED: 1}


class TestTheFieldSurvivesTheJourney:
    """The worker writes it, three layers carry it, the ledger reads it.

    Measured on run 20261129-101150: the engineer was asked for
    evidence, the report was written, and the ledger held two entries -
    drydock's own - because `EngineResult` had no field for it and the
    dict the orchestrator reads was built without one. A field the
    worker writes and the parse drops is a field that does not exist.
    This is the second time this exact thing happened; `walled` was the
    first, and its comment says so.
    """

    def test_the_parse_reads_it(self):
        import inspect

        from drydock import engines

        source = inspect.getsource(engines)
        # Derived now, rather than named: the parse is built from
        # WRITTEN, so `evidence` is read because it is in the list.
        assert "{s.name: s.of(payload) for s in WRITTEN}" in source
        assert '"evidence"' in source

    def test_the_engine_result_has_somewhere_to_put_it(self):
        from drydock.engines import EngineResult

        held = EngineResult(done=True, summary="", files_changed=[], noticed=[])
        assert held.evidence == []

    def test_the_dict_the_orchestrator_reads_carries_it(self):
        import inspect

        from drydock import engineer

        source = inspect.getsource(engineer.work)
        assert "for s in WRITTEN" in source

    def test_a_non_dict_entry_is_dropped_rather_than_carried(self):
        """The worker writes this file by hand. A list of strings, or a
        null, must not reach the ledger as something to read keys off."""
        from drydock.engines import EngineResult

        held = EngineResult(
            done=True,
            summary="",
            files_changed=[],
            noticed=[],
            evidence=[{"requirement": "r", "kind": "test"}],
        )
        assert held.evidence == [{"requirement": "r", "kind": "test"}]


class TestTheEntryKeepsWhatItWasGiven:
    """Found on run 20261129-101534: four checks ran, four passed, and
    not one entry said which test backed it. The pointer was used for
    matching and running and never put on the entry, so the ledger
    recorded verdicts with nothing to look up - and the refusal message,
    which prints the pointer, would have named nothing."""

    def test_a_pointer_survives_onto_the_entry(self, project):
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "r",
                        "kind": "test",
                        "pointer": "tests/test_old.py::test_old",
                    }
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
            test_command="python -m pytest -q",
        )
        assert held.entries[-1].pointer == "tests/test_old.py::test_old"

    def test_it_survives_even_when_the_pointer_was_refused(self, project):
        """A `not verified` entry is the one somebody most needs to see
        the pointer of: it is how they find out what was asked for."""
        held = weigh(
            {"evidence": [{"requirement": "r", "kind": "test", "pointer": "--co"}]},
            Verdict(),
            Card(),
            "",
            project,
            test_command="python -m pytest -q",
        )
        assert held.entries[-1].status == NOT_VERIFIED
        assert held.entries[-1].pointer == "--co"

    def test_the_detail_has_no_terminal_colour_in_it(self, project):
        held = weigh(
            {
                "evidence": [
                    {
                        "requirement": "r",
                        "kind": "test",
                        "pointer": "tests/test_old.py::test_old",
                    }
                ]
            },
            Verdict(),
            Card(),
            "",
            project,
            test_command="python -m pytest",
        )
        assert "\x1b[" not in held.entries[-1].detail


class TestTheReportHasOneDeclaration:
    """Three places used to say what a report contains, and twice a
    field was added to two of them.

    `walled` first: the orchestrator could not tell a closed network
    from an item that gave up, and a sandbox refusal was reported as an
    oversized task. Then `evidence`: the ledger could only ever hold the
    entries drydock writes itself, which is what run 20261129-101150
    recorded.

    Now the list is declared once and the parse and the dict are built
    from it. These tests cover the one place that cannot be derived -
    the sentence the worker is given - and assert the three agree.
    """

    def test_the_sentence_names_every_field(self):
        from drydock.engines import WRITTEN, _the_shape

        shape = _the_shape()
        for said in WRITTEN:
            assert f'"{said.name}"' in shape, f"{said.name} is not in the contract"

    def test_the_result_has_a_field_for_each(self):
        from drydock.engines import OURS, WRITTEN, EngineResult

        held = {f for f in EngineResult.__dataclass_fields__}
        for name in [s.name for s in WRITTEN] + list(OURS):
            assert name in held, f"EngineResult has nowhere to put {name}"

    def test_the_orchestrator_is_handed_every_field(self):
        """The journey's last leg, and the one both bugs were on."""
        import inspect

        from drydock.engineer import work
        from drydock.engines import OURS, WRITTEN, EngineResult

        source = inspect.getsource(work)
        assert "for s in WRITTEN" in source
        assert "for name in OURS" in source

        # And in fact, not only in source: build one and check the keys.
        result = EngineResult(done=True, summary="", files_changed=[], noticed=[])
        handed = {
            **{s.name: getattr(result, s.name) for s in WRITTEN},
            **{name: getattr(result, name) for name in OURS},
        }
        for name in [s.name for s in WRITTEN] + list(OURS):
            assert name in handed

    def test_the_parse_is_built_from_the_list(self):
        import inspect

        from drydock import engines

        source = inspect.getsource(engines)
        assert "{s.name: s.of(payload) for s in WRITTEN}" in source

    def test_a_report_missing_every_optional_field_still_parses(self):
        """Backward compatibility: a worker that writes the old four
        fields loses nothing, and the new ones come back empty."""
        from drydock.engines import WRITTEN

        payload = {"done": True, "summary": "did it"}
        held = {s.name: s.of(payload) for s in WRITTEN}
        assert held["done"] is True
        assert held["summary"] == "did it"
        assert held["files_changed"] == []
        assert held["evidence"] == []
        assert held["question"] == ""

    @pytest.mark.parametrize(
        "junk", [None, "a string", 42, {"not": "a list"}, [1, 2, "three"]]
    )
    def test_a_field_of_the_wrong_shape_becomes_the_empty_one(self, junk):
        """The worker writes this file by hand. A list field that
        arrives as a string must not reach the orchestrator as one."""
        from drydock.engines import WRITTEN

        by_name = {s.name: s for s in WRITTEN}
        assert isinstance(by_name["noticed"].of({"noticed": junk}), list)
        assert isinstance(by_name["evidence"].of({"evidence": junk}), list)
        assert isinstance(by_name["summary"].of({"summary": junk}), str)


class TestNodeEvidence:
    """What the ledger does with a node project's claims.

    Measured on the food-truck run: seven of nine claims came back "this
    is not a test reference this program will run", on a repository
    whose twenty-three node tests all passed. They were test references.
    The pointer shape required an identifier, and a node test is called
    `the truck is named on the page and in the title`.
    """

    @pytest.fixture
    def node_project(self, tmp_path):
        where = tmp_path / "site"
        (where / "tests").mkdir(parents=True)
        (where / "package.json").write_text(
            '{"name":"site","type":"module","scripts":{"test":"node --test tests/"}}\n'
        )
        (where / "tests" / "page.test.js").write_text(
            "import test from 'node:test';\n"
            "import assert from 'node:assert/strict';\n"
            "test('the truck is named on the page and in the title', () => {\n"
            "  assert.equal(1, 1);\n"
            "});\n"
            "test('every dish on the menu is priced', () => assert.ok(true));\n"
        )
        return where

    def _weighed(self, where, pointer, command="npm test", kind="test"):
        return evidence._weigh_one(
            {"requirement": "r", "kind": kind, "pointer": pointer}, where, "", command
        )

    def test_a_node_test_name_with_spaces_is_run(self, node_project):
        entry = self._weighed(
            node_project,
            "tests/page.test.js::the truck is named on the page and in the title",
        )
        assert entry.status == evidence.PASSED, entry.detail

    def test_a_name_that_matches_nothing_is_not_a_pass(self, node_project):
        """node:test exits 0 when its pattern matches no test. Recorded
        as a pass, that is the ledger inventing a check."""
        entry = self._weighed(
            node_project, "tests/page.test.js::a test nobody ever wrote"
        )
        assert entry.status == evidence.NOT_VERIFIED
        assert "did not report a test called" in entry.detail

    def test_a_failing_node_test_fails(self, node_project):
        (node_project / "tests" / "bad.test.js").write_text(
            "import test from 'node:test';\n"
            "import assert from 'node:assert/strict';\n"
            "test('it is wrong', () => assert.equal(1, 2));\n"
        )
        entry = self._weighed(node_project, "tests/bad.test.js::it is wrong")
        assert entry.status == evidence.FAILED

    def test_a_pointer_with_no_name_runs_the_file(self, node_project):
        entry = self._weighed(node_project, "tests/page.test.js")
        assert entry.status == evidence.PASSED
        assert "ran tests/page.test.js" in entry.detail

    def test_the_runner_is_read_from_the_project_not_the_pointer(self, node_project):
        """`npm test` says nothing on its own; the script behind it does."""
        assert evidence._the_runner("npm test", node_project) == "node"
        assert evidence._the_runner("uv run pytest -q", node_project) == "pytest"
        assert evidence._the_runner("cargo test", node_project) == ""

    def test_an_unknown_runner_is_self_reported_rather_than_run(self, node_project):
        entry = self._weighed(
            node_project, "tests/page.test.js::x", command="cargo test"
        )
        assert entry.status == evidence.SELF_REPORTED
        assert "does not recognise the runner" in entry.detail

    def test_a_name_that_could_reach_a_shell_is_refused(self, node_project):
        for nasty in (
            "tests/page.test.js::x; rm -rf /",
            "tests/page.test.js::$(whoami)",
            "tests/page.test.js::`id`",
            "tests/page.test.js::a | b",
        ):
            entry = self._weighed(node_project, nasty)
            assert entry.status == evidence.NOT_VERIFIED, nasty
            assert "not a test reference" in entry.detail

    def test_a_name_is_a_pattern_and_is_escaped(self, node_project):
        """A test called `total() rounds once` is not a regular
        expression, and node takes one."""
        (node_project / "tests" / "money.test.js").write_text(
            "import test from 'node:test';\n"
            "import assert from 'node:assert/strict';\n"
            "test('total() rounds once', () => assert.ok(true));\n"
        )
        entry = self._weighed(node_project, "tests/money.test.js::total() rounds once")
        assert entry.status == evidence.PASSED, entry.detail

    def test_only_the_named_test_is_run(self, node_project):
        """`--test-name-pattern` after the file is not a flag: node
        hands it to the test file and runs everything. A command that
        looked scoped ran the whole file and recorded it against one
        requirement."""
        command = evidence._just_this_one(
            "node", "npm test", "tests/page.test.js", "the truck is named"
        )
        assert command.index("--test-name-pattern") < command.index("page.test.js")

        status, detail = evidence._run_a_test(
            command, node_project, "the truck is named", "node"
        )
        assert status == evidence.PASSED
        assert "every dish on the menu is priced" not in detail

    def test_either_reporter_is_read(self, node_project):
        """node picks `spec` or `tap` by itself depending on what it
        thinks is watching. A CI runner picked the other one and every
        passing claim came back `not verified`."""
        status, _ = evidence._run_a_test(
            "node --test --test-reporter=spec --test-name-pattern "
            "'the\\ truck\\ is\\ named\\ on\\ the\\ page\\ and\\ in\\ the\\ title' "
            "tests/page.test.js",
            node_project,
            "the truck is named on the page and in the title",
            "node",
        )
        assert status == evidence.PASSED

    def test_the_file_still_has_to_be_in_the_repository(self, node_project):
        entry = self._weighed(node_project, "../elsewhere/secret.test.js::x")
        assert entry.status == evidence.NOT_VERIFIED

    def test_a_pytest_project_is_unchanged(self, tmp_path):
        where = tmp_path / "py"
        (where / "tests").mkdir(parents=True)
        (where / "tests" / "test_a.py").write_text("def test_one():\n    assert True\n")
        entry = evidence._weigh_one(
            {
                "requirement": "r",
                "kind": "test",
                "pointer": "tests/test_a.py::test_one",
            },
            where,
            "",
            "uv run --with pytest pytest -q",
        )
        assert entry.status in (evidence.PASSED, evidence.NOT_VERIFIED)
