"""One agent owns the task, and a missing report cannot throw the work away.

Every test here is the run that caused this architecture, asked a
different way. Run `20261129-123523`: the engineer built a site, got
twenty-seven tests passing, looked at the rendered page, fixed two real
problems, and wrote `done: true` on its sixtieth turn. The turn cap
dropped that one tool call - the only unexecuted call in a session of
213 rows - and drydock read the missing file as a failed item, reverted
the site, asked a model whether the task could be split, split it into
three, and started a new worker on an empty repository.

So the thing pinned hardest in here is that no report, a used-up turn
cap and an exit code of 1 are not verdicts on the work: what was done is
read from the repository and verified there. Nothing splits. Nothing
starts a second agent. Work is reverted only when a code gate refuses
it, and the reason names the gate.

The agent is a stand-in - these tests spend no model calls - but the
verifier, the inspector, the evidence ledger, the branch, the commit and
the revert are all the real ones, running against a real git repository
with a real test command in it.
"""

import inspect
import subprocess
from pathlib import Path

import pytest

from drydock import lifecycle, solo
from drydock.engines import Done
from drydock.policy import DEEP, FAST, at_least, floor_for, of
from drydock.run import Run

# The fixture's suite is a plain node program rather than `node --test`.
# Measured on CI: the runner's node found no tests at all with
# `node --test`, so the baseline was 0, every verification said "ran 0
# tests", and nine tests failed for a reason that had nothing to do with
# what they were testing. Discovery rules differ between node versions;
# a file that counts its own checks and prints the total does not.
HEAD = """import assert from 'node:assert/strict';
import {sum} from './sum.js';

let passed = 0;
let failed = 0;
const test = (name, fn) => {
  try { fn(); passed++; } catch (e) { failed++; console.log('not ok ' + name); }
};
test.skip = () => {};

"""
TAIL = """
console.log(failed ? `${failed} failed, ${passed} passed` : `${passed} passed`);
process.exit(failed ? 1 : 0);
"""
ADDS = "test('it adds', () => assert.equal(sum(1, 2), 3));\n"
PASSES = HEAD + ADDS + TAIL


def _the_code(module) -> str:
    """A module's source with its own prose taken out.

    The docstrings in `lifecycle` name every legacy component it
    bypasses, which is the point of them - and would make a test for
    "this module never calls the planner" fail on the sentence saying
    it does not.
    """
    import ast

    tree = ast.parse(inspect.getsource(module))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            node.value.value = ""
    return ast.unparse(tree)


def _git(where, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.fixture
def project(tmp_path):
    """A repository with a real test command and one passing test."""
    where = tmp_path / "project"
    where.mkdir()
    (where / "package.json").write_text(
        '{"name":"x","type":"module","scripts":{"test":"node tests.js"}}\n'
    )
    (where / "sum.js").write_text("export const sum = (a, b) => a + b;\n")
    (where / "tests.js").write_text(PASSES)
    _git(where, "init", "-q", "-b", "main")
    _git(where, "config", "user.email", "nobody@example.com")
    _git(where, "config", "user.name", "Nobody")
    _git(where, "add", "-A")
    _git(where, "commit", "-q", "-m", "before drydock")

    # Measured once, here, rather than discovered nine failures later:
    # if this machine cannot run the fixture's own suite and have the
    # count read back, nothing below is testing what it says it is. It
    # says so and stops instead.
    from drydock.analyst import baseline
    from drydock.detect import detect

    before = baseline(where, detect(where))
    if before.tests_run != 1:
        pytest.skip(
            "the fixture's suite did not report one test on this machine: "
            f"{before.tests_run} run, builds={before.builds}. node is "
            "needed for these."
        )
    return where


@pytest.fixture
def run(project, tmp_path, monkeypatch):
    monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
    monkeypatch.setattr("drydock.run._used_to_be", lambda: tmp_path / "old")
    monkeypatch.delenv(solo.BACK, raising=False)
    monkeypatch.delenv(solo.FLAG, raising=False)
    return Run.start(project, "make sum() handle three arguments")


class Agent:
    """A stand-in for the one session: it changes files and reports.

    Each act is `(what it does to the repository, what it says about
    it)`. The last act repeats, so a test that only cares about the
    first attempt does not have to write the others.
    """

    def __init__(self, *acts):
        self.acts = list(acts)
        self.calls: list[dict] = []

    def __call__(
        self, run, where, item, policy, engine, model, on_event, resume, feedback
    ):
        self.calls.append(
            {"resume": resume, "feedback": feedback, "turns": policy.turns_alone}
        )
        change, said = self.acts[min(len(self.calls) - 1, len(self.acts) - 1)]
        if change:
            change(Path(where))
        return said

    @property
    def resumes(self) -> list[str]:
        return [c["resume"] for c in self.calls]


def _works(where: Path) -> None:
    """A change that is good: the code and a test for it."""
    (where / "sum.js").write_text(
        "export const sum = (...n) => n.reduce((a, b) => a + b, 0);\n"
    )
    (where / "tests.js").write_text(
        HEAD
        + ADDS
        + "test('it adds three', () => assert.equal(sum(1, 2, 3), 6));\n"
        + TAIL
    )


def _breaks(where: Path) -> None:
    """A change that leaves the suite red."""
    (where / "sum.js").write_text("export const sum = (a, b) => a - b;\n")


def _removes_a_test(where: Path) -> None:
    """A change that gets the suite green by deleting the awkward test."""
    (where / "sum.js").write_text("export const sum = (a, b) => a - b;\n")
    (where / "tests.js").write_text(HEAD + TAIL)


def _silences_a_test(where: Path) -> None:
    """A change that keeps the count up and switches a test off.

    Two new checks for one skipped one, so the suite is green and the
    count has gone up. The verifier cannot see this; the inspector
    reads the diff and can.
    """
    (where / "sum.js").write_text("export const sum = (a, b) => a - b;\n")
    (where / "tests.js").write_text(
        HEAD
        + ADDS.replace("test('it adds'", "test.skip('it adds'")
        + "test('one', () => assert.equal(1, 1));\n"
        + "test('two', () => assert.equal(2, 2));\n"
        + TAIL
    )


def _nothing(where: Path) -> None:
    return None


# The report a turn cap ate. This is the exact shape of the run that
# caused all of this: the work is done and the agent said nothing.
SILENT = Done(
    session="s1",
    said_done=None,
    summary="",
    why="it stopped after 60 turns, which is every one of the 60 it was given, exiting 1",
    turns=60,
    capped=True,
)
SAID_DONE = Done(session="s1", said_done=True, summary="made sum() variadic", turns=12)


def _once(run, agent, monkeypatch, policy=None, **kw):
    monkeypatch.setattr(lifecycle, "_agent", agent)
    return lifecycle.once(run, policy=policy or of(FAST), **kw)


# --------------------------------------------------------------------------
# The root cause
# --------------------------------------------------------------------------


class TestAMissingReportIsNotAFailure:
    def test_a_finished_job_with_no_report_is_kept(self, run, project, monkeypatch):
        """The run this architecture exists because of.

        The agent did the work and its report was the turn that ran out.
        The suite passes. There is nothing wrong with this job.
        """
        agent = Agent((_works, SILENT))
        done = _once(run, agent, monkeypatch)

        result = done.results[0]
        assert result.outcome.value == "done", result.note
        assert result.commit
        assert "tests.js" in _git(project, "show", "--stat", "HEAD")
        # And the work is still in the tree, which is the whole point.
        assert "reduce" in (project / "sum.js").read_text()

    def test_the_turn_cap_is_not_a_verdict(self, run, monkeypatch):
        """ "It used all 60 turns" used to be followed by "which usually
        means the item is too large" - and that sentence split a
        finished website into three."""
        agent = Agent((_works, SILENT))
        done = _once(run, agent, monkeypatch)

        note = done.results[0].note
        assert "too large" not in note
        assert "split" not in note

    def test_the_agent_is_asked_once(self, run, monkeypatch):
        """No second worker, ever, for a job that passed."""
        agent = Agent((_works, SILENT))
        _once(run, agent, monkeypatch)

        assert len(agent.calls) == 1
        assert agent.resumes == [""]

    def test_the_summary_says_where_it_came_from(self, run, monkeypatch):
        """A run with no report still reads honestly: this is the
        repository's account, not the agent's."""
        agent = Agent((_works, SILENT))
        _once(run, agent, monkeypatch)

        assert lifecycle.NOTHING_SAID in _git(run.repo, "log", "-1", "--format=%B")

    def test_nothing_in_here_can_split_anything(self):
        for gone in ("_split_it", "planner.split", "can_be_split", "plan_waves"):
            assert gone not in _the_code(lifecycle), gone

    def test_nothing_in_here_asks_a_model_before_the_work(self):
        """No survey, no architect, no designer, no planner."""
        for gone in ("start.begin", "begin(", "planner.plan", "survey("):
            assert gone not in _the_code(lifecycle), gone


# --------------------------------------------------------------------------
# What a verified failure does
# --------------------------------------------------------------------------


class TestABoundedCorrectionInTheSameSession:
    def test_a_red_suite_is_sent_back_to_the_same_session(
        self, run, project, monkeypatch
    ):
        agent = Agent((_breaks, SAID_DONE), (_works, SAID_DONE))
        done = _once(run, agent, monkeypatch)

        assert len(agent.calls) == 2
        # The second attempt carried on where the first stopped.
        assert agent.resumes == ["", "s1"]
        assert done.results[0].outcome.value == "done"
        assert done.results[0].attempts == 2

    def test_the_feedback_is_specific_and_names_the_gate(
        self, run, project, monkeypatch
    ):
        agent = Agent((_breaks, SAID_DONE), (_works, SAID_DONE))
        _once(run, agent, monkeypatch)

        said = agent.calls[1]["feedback"]
        assert "verifier refused it" in said
        # The actual output, not a summary of it.
        assert "test" in said.lower()
        assert "do not revert what you have done" in said
        assert "do not weaken a test" in said

    def test_the_work_is_still_there_when_it_is_sent_back(
        self, run, project, monkeypatch
    ):
        """Nothing is reverted between attempts. The agent is being
        asked to fix its own change, not to make it again."""
        seen = {}

        def look(where: Path) -> None:
            seen["sum"] = (where / "sum.js").read_text()

        agent = Agent((_breaks, SAID_DONE), (look, SAID_DONE), (_works, SAID_DONE))
        _once(run, agent, monkeypatch, policy=of(DEEP))

        assert "a - b" in seen["sum"]

    def test_corrections_are_bounded_by_the_profile(self, run, monkeypatch):
        """One on fast, two on deep. The only loop left."""
        agent = Agent((_breaks, SAID_DONE))
        _once(run, agent, monkeypatch, policy=of(FAST))
        assert len(agent.calls) == 2

    def test_deep_gets_one_more(self, run, monkeypatch):
        agent = Agent((_breaks, SAID_DONE))
        _once(run, agent, monkeypatch, policy=of(DEEP))
        assert len(agent.calls) == 3

    def test_when_it_runs_out_the_work_is_reverted_and_the_gate_is_named(
        self, run, project, monkeypatch
    ):
        agent = Agent((_breaks, SAID_DONE))
        done = _once(run, agent, monkeypatch, policy=of(FAST))

        result = done.results[0]
        assert result.outcome.value == "reverted"
        assert "verifier refused this" in result.note
        # The tree is back where it started, and what was thrown away is
        # recorded first.
        assert (
            project / "sum.js"
        ).read_text() == "export const sum = (a, b) => a + b;\n"
        assert result.checkpoint


class TestOnlyACodeGateReverts:
    def test_the_verifier_still_counts_the_tests(self, run, project, monkeypatch):
        """Green suite, fewer tests. Arithmetic, not judgement."""
        agent = Agent((_removes_a_test, SAID_DONE))
        done = _once(run, agent, monkeypatch, policy=of(FAST))

        result = done.results[0]
        assert result.outcome.value == "reverted"
        assert "verifier" in result.note
        assert "0 tests" in result.note
        assert "it adds" in (project / "tests.js").read_text()

    def test_the_inspector_still_refuses_a_silenced_test(
        self, run, project, monkeypatch
    ):
        """A skipped test with the count kept up: the one the verifier
        cannot see, which is why the inspector reads the diff."""
        agent = Agent((_silences_a_test, SAID_DONE))
        done = _once(run, agent, monkeypatch, policy=of(FAST))

        result = done.results[0]
        assert result.outcome.value == "reverted"
        assert "inspector" in result.note
        assert "it adds" in (project / "tests.js").read_text()
        assert "test.skip('it adds'" not in (project / "tests.js").read_text()

    def test_a_missing_report_never_appears_in_the_reason(
        self, run, project, monkeypatch
    ):
        """A failure is always a gate's refusal, never a missing file."""
        agent = Agent((_breaks, SILENT))
        done = _once(run, agent, monkeypatch, policy=of(FAST))

        note = done.results[0].note
        assert "report" not in note
        assert "verifier" in note

    def test_nothing_changed_is_blocked_and_reverts_nothing(
        self, run, project, monkeypatch
    ):
        """The one honest "nothing happened": there is nothing to verify
        and nothing to throw away."""
        agent = Agent((_nothing, Done(session="s1", said_done=None, why="it stopped")))
        done = _once(run, agent, monkeypatch)

        result = done.results[0]
        assert result.outcome.value == "blocked"
        assert len(agent.calls) == 1
        assert _git(project, "status", "--porcelain") == ""


# --------------------------------------------------------------------------
# What is preserved
# --------------------------------------------------------------------------


class TestEverythingThatWasKept:
    def test_the_branch_is_the_legacy_one_from_the_same_function(
        self, run, project, monkeypatch
    ):
        agent = Agent((_works, SILENT))
        done = _once(run, agent, monkeypatch)

        assert _git(project, "rev-parse", "--abbrev-ref", "HEAD") == done.branch
        assert done.anchor
        assert "lifecycle" not in inspect.getsource(
            __import__("drydock.orchestrate", fromlist=["x"]).take_the_branch
        )
        assert "take_the_branch" in inspect.getsource(lifecycle.once)

    def test_main_is_untouched(self, run, project, monkeypatch):
        before = _git(project, "rev-parse", "main")
        _once(run, Agent((_works, SILENT)), monkeypatch)
        assert _git(project, "rev-parse", "main") == before

    def test_the_boundary_is_measured_and_recorded(self, run, monkeypatch):
        done = _once(run, Agent((_works, SILENT)), monkeypatch)
        assert done.boundary

    def test_the_session_is_on_the_record(self, run, monkeypatch):
        done = _once(run, Agent((_works, SAID_DONE)), monkeypatch)
        assert done.session == "s1"

    def test_the_evidence_ledger_is_built(self, run, monkeypatch):
        """The crew's own two entries, and the agent's claims weighed."""
        said = Done(
            session="s1",
            said_done=True,
            summary="done",
            evidence=[
                {
                    "requirement": "sum() takes three arguments",
                    "kind": "test",
                    "pointer": "tests.js",
                },
                {"requirement": "nothing else changed", "kind": "invariant"},
            ],
        )
        done = _once(run, Agent((_works, said)), monkeypatch)

        entries = done.results[0].evidence
        kinds = {e["kind"] for e in entries}
        assert {"verifier", "inspector"} <= kinds
        assert any(e["status"] == "check passed" for e in entries)
        assert any(e["status"] == "not verified" for e in entries)

    def test_a_failed_claim_is_feedback_rather_than_a_revert(
        self, run, project, monkeypatch
    ):
        """It used to send the item back through the retry loop. It is
        the same loop now, with one bound and the same session."""
        said = Done(
            session="s1",
            said_done=True,
            summary="done",
            evidence=[
                {
                    "requirement": "three arguments",
                    "kind": "test",
                    "pointer": "nope.test.js",
                }
            ],
        )
        done = _once(run, Agent((_works, said)), monkeypatch)
        # A pointer this program cannot run is `not verified`, which
        # stops nothing.
        assert done.results[0].outcome.value == "done"

    def test_the_risk_floor_still_raises_and_changes_only_policy(self):
        raised = floor_for("migrate the users table to the new schema")
        assert raised
        policy = at_least(of(FAST), raised.floor)
        assert policy.profile == DEEP
        # More correction and the diff read - not a different program.
        assert policy.corrections > of(FAST).corrections
        assert policy.read_the_diff


class TestTheSameEngineForEveryProfile:
    @pytest.mark.parametrize("profile", ["fast", "balanced", "deep"])
    def test_every_profile_takes_the_one_agent_path(self, run, profile, monkeypatch):
        run.plan = solo.one_item(
            run.task,
            __import__("drydock.detect", fromlist=["x"]).detect(Path(run.repo)),
        )
        assert lifecycle.takes_it(run) is True

    @pytest.mark.parametrize("profile", ["fast", "balanced", "deep"])
    def test_and_is_given_the_same_session_the_same_way(
        self, run, project, profile, monkeypatch
    ):
        agent = Agent((_works, SILENT))
        _once(run, agent, monkeypatch, policy=of(profile))
        assert len(agent.calls) == 1
        # The budget differs, which is what a profile is for.
        assert agent.calls[0]["turns"] == of(profile).turns_alone

    def test_the_office_and_the_command_line_ask_one_question(self):
        from drydock import cli, session

        for source in (
            inspect.getsource(cli._cmd_run),
            inspect.getsource(session.Session._work_the_plan),
        ):
            assert "lifecycle.takes_it(" in source

    def test_the_legacy_path_is_still_reachable(self, run, monkeypatch):
        monkeypatch.setenv(solo.BACK, "1")
        assert solo.wanted() is False
        assert lifecycle.takes_it(run) is False

    def test_a_legacy_plan_with_items_goes_to_the_item_loop(self, run, monkeypatch):
        from drydock.models import Item, Plan

        run.plan = Plan(
            summary="two",
            items=[
                Item(
                    id=i,
                    title=f"item {i}",
                    rationale="x",
                    files=[],
                    verify_with="tests",
                )
                for i in (1, 2)
            ],
        )
        assert lifecycle.takes_it(run) is False


class TestHowACorrectionCarriesOn:
    """The mechanism under `resume`, measured against the real CLI.

    Written down here rather than re-run: `claude --resume <id> -p` with
    the prompt on stdin - which is how `_worker` feeds every worker -
    comes back in the same session and still has its context. Probed on
    29 November 2026: a session told to remember a word answered with
    that word after being resumed, without reading any file.
    """

    def test_the_flag_is_in_the_argv_only_when_a_session_is_being_resumed(self):
        source = inspect.getsource(
            __import__("drydock.engines", fromlist=["x"]).ClaudeCodeEngine._worker
        )
        assert '*(["--resume", resume] if resume else []),' in source

    def test_the_report_is_cleared_before_a_resumed_attempt(self):
        """A report left by the first attempt would otherwise be read as
        the correction's - a correction that reports the success of the
        thing it was sent to fix."""
        source = inspect.getsource(
            __import__("drydock.engines", fromlist=["x"]).ClaudeCodeEngine.autonomous
        )
        assert source.index("report_file.unlink(missing_ok=True)") < source.index(
            "self._worker("
        )

    def test_the_session_is_what_the_next_attempt_is_given(self, run, monkeypatch):
        agent = Agent(
            (_breaks, Done(session="made-up-id", said_done=True, summary="x")),
            (_works, Done(session="made-up-id", said_done=True, summary="x")),
        )
        _once(run, agent, monkeypatch)
        assert agent.resumes == ["", "made-up-id"]


def test_what_the_session_cost_is_counted(run, monkeypatch):
    """`Run.spend` takes a number or a usage object, not the dict the
    engine reports. The first version handed it the dict, so every
    session was recorded as costing nothing."""
    agent = Agent((_works, Done(session="s1", said_done=True, dollars=2.5)))
    done = _once(run, agent, monkeypatch)

    assert done.cost == 2.5
    assert [(s.station, s.dollars) for s in done.timeline] == [("engineer", 2.5)]


class TestAProjectThatHadNoTestsWhenItStarted:
    """The greenfield case, which is how this program is most used.

    Measured on the food-truck validation run: the repository was empty,
    so the baseline had no tests, so the item said "build", so the
    twenty-three tests the agent wrote and left green were never run by
    drydock. The acceptance for an entire website was that
    `node build.js` exited 0 - and the ledger still said "the project
    still builds and its tests still pass".
    """

    @pytest.fixture
    def empty(self, tmp_path, monkeypatch):
        """A repository with nothing in it, as a new project is."""
        where = tmp_path / "greenfield"
        where.mkdir()
        (where / "README.md").write_text("# nothing here yet\n")
        _git(where, "init", "-q", "-b", "main")
        _git(where, "config", "user.email", "nobody@example.com")
        _git(where, "config", "user.name", "Nobody")
        _git(where, "add", "-A")
        _git(where, "commit", "-q", "-m", "an empty project")
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        monkeypatch.setattr("drydock.run._used_to_be", lambda: tmp_path / "old")
        monkeypatch.delenv(solo.BACK, raising=False)
        return Run.start(where, "build me a thing, with tests")

    def _a_project(self, where: Path, passing: bool) -> None:
        """What an agent leaves behind: a toolchain that did not exist."""
        (where / "package.json").write_text(
            '{"name":"x","type":"module","scripts":'
            '{"build":"node build.js","test":"node tests.js"}}\n'
        )
        (where / "build.js").write_text("console.log('built');\n")
        (where / "sum.js").write_text(
            "export const sum = (a, b) => a + b;\n"
            if passing
            else "export const sum = (a, b) => a - b;\n"
        )
        (where / "tests.js").write_text(PASSES)

    def test_the_suite_it_wrote_is_run(self, empty, monkeypatch):
        agent = Agent((lambda w: self._a_project(w, True), SILENT))
        done = _once(empty, agent, monkeypatch)

        result = done.results[0]
        assert result.outcome.value == "done", result.note
        # The number is the point: "compiles" is what this used to say.
        assert result.tests_run == 1
        assert "1 tests pass" in result.note
        assert {c.name for c in result.checks} == {"build", "tests"}

    def test_a_failing_suite_it_wrote_is_refused(self, empty, monkeypatch):
        """The whole of the regression, in one assertion.

        Before this, a greenfield item was verified by its build alone:
        `node build.js` exits 0 whatever the tests say, so this was
        accepted and committed.
        """
        agent = Agent((lambda w: self._a_project(w, False), SILENT))
        done = _once(empty, agent, monkeypatch, policy=of(FAST))

        result = done.results[0]
        assert result.outcome.value == "reverted"
        assert "verifier" in result.note
        assert "failing" in result.note or "failed" in result.note

    def test_a_project_with_no_suite_at_all_is_still_judged_by_its_build(
        self, empty, monkeypatch
    ):
        """The escape this must not close. A project that genuinely has
        no tests is not refused for not having them."""

        def only_a_build(where: Path) -> None:
            (where / "package.json").write_text(
                '{"name":"x","type":"module","scripts":{"build":"node build.js"}}\n'
            )
            (where / "build.js").write_text("console.log('built');\n")

        done = _once(empty, Agent((only_a_build, SILENT)), monkeypatch)

        assert done.results[0].outcome.value == "done"
        assert done.results[0].tests_run == 0

    def test_the_decision_is_made_by_verify_and_nothing_else(self):
        """One call, so the question "is there a suite now" is asked in
        the one place that knows how to ask it."""
        source = inspect.getsource(lifecycle._check)
        assert source.count("verify(") == 1
        assert "verify_build(" not in source
