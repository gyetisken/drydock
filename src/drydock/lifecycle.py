"""One agent, the whole task, and then everything that checks it.

WHAT THIS REPLACES, AND THE RUN THAT PAID FOR IT

A real job, 29 November 2026, run `20261129-123523`: "I need a simple
website for my food truck". The engineer read the repository, wrote the
page, its stylesheet, six drawings and a test suite, ran the suite until
twenty-seven tests passed, started the project, looked at the rendered
page at two widths, found two real problems - a menu that left the right
half of the page empty and a lemon wedge that made a flatbread read as a
frying pan - fixed both, re-ran the suite, and wrote its report saying
`done: true`.

Drydock threw all of it away, split the task into three, and started a
new worker that began by reading the repository again. Sixteen minutes
in, the person stopped it and did the job with plain Claude Code in
about two.

The cause is one line, and it is not splitting. The session transcript
holds 65 assistant messages and 43 tool results, and exactly one tool
call in it was never executed: the last one, `Write
.drydock-report.json`. The turn cap was sixty. The report was the
sixtieth turn. Claude Code exited 1 with `error_max_turns` and the
pending call was dropped.

Then, in order:

  `engines.work`     no report file, so `done=False` and the summary
                     became "the worker stopped without writing a
                     report and exited 1. It used all 60 turns it was
                     given, which usually means the item is too large to
                     be one item"
  `orchestrate`      `if not report.get("done"): here.discard()` - the
                     revert, which removed the whole site
  the split gate     a blocked item with its attempts used asks the
                     model whether it can be cut up; it said yes
  the next wave      a fresh worker, no context, reading an empty
                     repository

Every one of those steps did exactly what it was written to do. The
architecture was wrong: the only channel for "did it work" was a file
the agent had to write as its last act, and the turn cap could delete
that act. A finished job then read as a failed one, and the failure path
was built to revert and decompose.

WHAT THIS DOES INSTEAD

One Claude Code session owns the task. It plans itself. When it stops -
finished, capped, or out of clock - this program reads what is actually
in the repository and verifies that: the build, the suite against the
count from before, the diff read for tests that were removed, skipped or
weakened, and the evidence ledger. The agent's report is read when it is
there and is not required for any of it.

A verified failure goes back to the same session, with the specific
output that failed, for a bounded number of corrections. Resumed, not
restarted: the agent still has the task and its own change in front of
it.

THE ONE RULE THAT REPLACED THE OLD ONES

  Work is reverted only when a code gate refuses it.

The verifier and the inspector are code: a test count and a diff read
by regular expressions. A missing report is not a refusal. A model's
opinion is not a refusal either, and the two that used to be able to
refuse are not here: the Reviewer, which read the diff against an item
nobody writes any more, is not run on this path at all, and the Critic
still looks once at the finished thing in the office - a thing to read,
not a gate. Nothing splits, nothing re-plans, and nothing starts a
second agent.

WHAT IS BYPASSED

`start.begin` (the Analyst, Architect, Designer and Planner in one
call), `planner.plan`, `planner.split`, `reviewer.review`,
`orchestrate.execute` and everything under it - waves, worktrees,
cherry-picks, the per-item retry, the split gate. They are still there,
still tested, and still reachable: `DRYDOCK_PLANNED=1` runs them.

WHAT IS KEPT, UNCHANGED

The branch (`orchestrate.take_the_branch`, the same function the legacy
path calls), the kernel boundary and its proof, the netjail, the
confinement hook, the tool pool, the verifier, the inspector, the
evidence ledger, the commit and the revert, the risk floor that raises a
migration to `deep`, the run record, and the explicit accept.
"""

import time
from dataclasses import dataclass
from pathlib import Path

from . import boundary, solo
from .analyst import baseline
from .detect import detect
from .evidence import Weighed, weigh
from .inspect import look
from .models import Check, ItemResult, Outcome
from .orchestrate import _verification_commands, take_the_branch
from .policy import Policy, of
from .repo import Repo
from .run import Run
from .verify import verify

# The agent's own account is worth having and is never the thing that
# decides. These are the two places it is read: the summary shown to a
# person, and the evidence it offered for the ledger to weigh.
NOTHING_SAID = "the agent left no report; what follows was read from the repository"


def takes_it(run) -> bool:
    """Whether this run is worked by one agent rather than by the item loop.

    Both callers ask this - the command line and the office - so there
    is one answer and they cannot disagree about which architecture a
    run is on.

    A plan with more than one item in it is a legacy plan: somebody ran
    `drydock survey` under `DRYDOCK_PLANNED=1`, or resumed a run from
    before this existed. The item loop still works those; nothing here
    can, because there is no item to work - there is a task.
    """
    if not solo.wanted():
        return False
    items = run.plan.items if run.plan else []
    return len(items) <= 1


@dataclass
class Checked:
    """What the code gates made of what is in the repository.

    It carries the verdict and the inspector's card themselves rather
    than copies of their fields, because the evidence ledger is handed
    the same two objects. The first version built a stand-in with the
    two attributes `weigh` happens to read, which is the kind of thing
    that agrees with itself right up until one of them grows a field.
    """

    passed: bool
    verdict: object
    card: object = None
    refused_by: str = ""

    @property
    def why(self) -> str:
        if self.refused_by == "inspector" and self.card is not None:
            return self.card.reason
        return self.verdict.reason

    @property
    def checks(self) -> list[Check]:
        return list(self.verdict.checks)

    @property
    def tests_run(self) -> int:
        return self.verdict.tests_run


def _nothing_changed(diff: str, files: list[str]) -> bool:
    return not diff.strip() and not files


def _what_the_agent_said(done) -> str:
    """The summary, from the agent if it left one."""
    said = (done.summary or "").strip()
    if said:
        return said
    return f"{NOTHING_SAID} ({done.why})"


def _check(repo: Repo, where: Path, run: Run, item, policy: Policy, on_gate) -> Checked:
    """Build it, run its suite, read its diff. All code, no model.

    The same two gates the legacy path uses, called the same way, on the
    working tree the agent left behind. Nothing here asks the agent
    whether it finished.
    """
    # `verify` decides, and it is the only thing that decides. The
    # branch that used to be here called `verify_build` directly
    # whenever the item said "build", which skipped every question
    # `verify` asks - including the one it was written to ask: a project
    # that has a suite now has its suite run, whatever the item said
    # before the work began.
    #
    # Measured, on the food-truck validation run: the repository was
    # empty, so the baseline had no tests, so the item said "build", so
    # the twenty-three tests the agent wrote and the suite it left green
    # were never run by this program. The acceptance for a website was
    # that `node build.js` exited 0.
    #
    # The commands are read here rather than at the start, so a project
    # that did not have a test command when the run began and has one
    # now is verified by it.
    commands = _verification_commands(where)
    verdict = verify(where, item.verify_with, run.verification_baseline, commands)
    if on_gate:
        on_gate(item, "verifier", verdict.passed, verdict.reason)
    if not verdict.passed:
        return Checked(passed=False, verdict=verdict, refused_by="verifier")

    diff = repo.pending()
    report_card = look(
        diff,
        allow_removals=item.removes_tests,
        repo=where,
        # No planner named the files, so the inspector is told what the
        # diff touched rather than what somebody expected it to touch.
        files=[],
    )
    if on_gate:
        on_gate(item, "inspector", report_card.clean, report_card.reason)
    if not report_card.clean:
        return Checked(
            passed=False, verdict=verdict, card=report_card, refused_by="inspector"
        )
    return Checked(passed=True, verdict=verdict, card=report_card)


def _weigh_what_was_asked(where: Path, diff: str, done, checked: Checked) -> Weighed:
    """The evidence ledger: the agent's claims, weighed by this program.

    Unchanged from the legacy path except where the claims come from -
    one session's report rather than one item's - and what a failed
    claim does. It used to send the item back through the retry loop;
    here it is feedback for the correction, which is what it always
    was.
    """
    return weigh(
        {"evidence": done.evidence},
        checked.verdict,
        checked.card,
        diff,
        where,
        _verification_commands(where).get("tests", ""),
    )


def _feedback(checked: Checked, ledger: Weighed) -> str:
    """What to send back, specifically, with the output that failed in it.

    Not "it failed, try again". The gate that refused, the reason it
    gave, and what to do with it - in the same session, so none of the
    context has to be rebuilt.
    """
    said = [
        (
            "This did not pass verification. Nothing has been reverted and "
            "your work is still here."
        ),
        "",
        f"The {checked.refused_by or 'check'} refused it:",
        "",
        checked.why.strip()[:4000],
    ]
    failed = [e for e in ledger.failed]
    if failed:
        said += [
            "",
            "And a check you offered as evidence did not hold:",
            "",
            *[f"  - {e.requirement}: {e.detail.strip()[:600]}" for e in failed],
        ]
    said += [
        "",
        (
            "Fix the cause. Do not start over, do not revert what you have "
            "done, and do not weaken a test to get past this. Then write "
            ".drydock-report.json again."
        ),
    ]
    return "\n".join(said)


def _said_so_far(run: Run, done, seconds: float, station: str = "engineer") -> None:
    """Count what the session cost, in the one place that counts things.

    A bare number, which `Run.spend` takes: the first version handed it
    the dict the engine reports and `spend` reads attributes, so every
    session was counted as costing nothing.
    """
    run.spend(done.dollars, station=station, item=1, seconds=seconds)


def once(
    run: Run,
    policy: Policy | None = None,
    engine: str = "claude",
    model: str = "opus",
    on_event=None,
    on_item=None,
    on_gate=None,
    should_stop=None,
    skills=None,
) -> Run:
    """Work the task with one agent, verify it, and keep or revert it.

    Returns the run with one result on it, the same shape the legacy
    path produces - so the record, the office, `drydock show`, the
    evidence ledger and accept/discard all work on it without knowing
    which path made it.
    """
    policy = policy or of(None)
    where = Path(run.repo)
    repo = Repo(where)
    chain = detect(where)

    # Measured, and on the record. The refusal, where there is one,
    # happens when the worker is started - see `boundary.require`.
    run.boundary = boundary.proof(where).say()
    if on_event:
        on_event("boundary", run.boundary)

    # The branch, the clean tree, the anchor: the same function the
    # legacy path calls.
    take_the_branch(repo, where, run)

    if not run.baseline:
        run.baseline = baseline(where, chain)
    if not run.plan or not run.plan.items:
        run.plan = solo.one_item(run.task, chain)
    run.skills_loaded = skills or []
    item = run.plan.items[0]
    run.save()

    if on_item:
        on_item(item, "start")
    if on_event:
        on_event("engine", solo.said(chain))

    result = _work_it(run, repo, where, item, policy, engine, model, on_event, on_gate)
    run.results = [result]
    run.save()
    if on_item:
        on_item(item, result.outcome.value)
    return run


def _agent(run, where, item, policy, engine, model, on_event, resume, feedback):
    """One session, started or resumed, with the task in front of it."""
    from .engineer import one_session

    return one_session(
        where,
        run,
        item,
        policy,
        engine=engine,
        model=model,
        on_event=on_event,
        resume=resume,
        feedback=feedback,
    )


def _work_it(run, repo, where, item, policy, engine, model, on_event, on_gate):
    """The session, the gates, and the bounded correction between them."""
    began = time.monotonic()
    session, attempt, last = "", 0, None
    while True:
        attempt += 1
        feedback = last if attempt > 1 else ""
        done = _agent(
            run, where, item, policy, engine, model, on_event, session, feedback
        )
        session = done.session or session
        run.session = session
        _said_so_far(run, done, time.monotonic() - began)
        run.save()

        if done.walled:
            # Nothing was learned and nothing was changed by anything we
            # did. Not a failure of the work, and not a thing to correct.
            repo.discard()
            return _blocked(item, attempt, f"{done.walled}. {done.why}")

        diff, files = repo.pending(), repo.changed_files()
        if _nothing_changed(diff, files):
            # The only honest "nothing happened". There is nothing to
            # verify and nothing to revert.
            return _blocked(
                item,
                attempt,
                (done.summary or "nothing in the repository changed")
                + f" ({done.why})",
            )

        checked = _check(repo, where, run, item, policy, on_gate)
        ledger = _weigh_what_was_asked(where, diff, done, checked)
        for said in ledger.failed:
            if on_event:
                on_event("evidence", f"{said.requirement} - {said.status}")

        if checked.passed and not ledger.failed:
            return _keep(
                repo, run, item, done, checked, ledger, attempt, files, on_event
            )

        # A failure that something can be done about. The same session,
        # the specific output, and a bound on how many times.
        if attempt > policy.corrections:
            return _give_up(repo, item, attempt, done, checked, ledger, on_event)
        last = _feedback(checked, ledger)
        if on_event:
            on_event(
                "engine",
                f"verification failed; one more attempt in the same session "
                f"({attempt} of {policy.corrections + 1})",
            )


def _keep(repo, run, item, done, checked, ledger, attempt, files, on_event):
    """Commit the work. One commit, on the run's branch, named by the task."""
    repo.sweep()
    commit = repo.commit(f"{item.title}\n\n{_what_the_agent_said(done)}")
    note = checked.why
    if ledger.entries:
        note += "\n" + ledger.summary()
    return ItemResult(
        item=item,
        outcome=Outcome.DONE,
        attempts=attempt,
        files_changed=files,
        checks=checked.checks,
        note=note,
        commit=commit,
        verified_commit=commit,
        tests_run=checked.tests_run,
        evidence=[vars(e) for e in ledger.entries],
        noticed=[f"agent: {w}" for w in (done.noticed or [])],
    )


def _give_up(repo, item, attempt, done, checked, ledger, on_event):
    """A code gate refused it and the corrections are used up.

    This is the only path that reverts work, and it says which gate and
    why. The commits are not anywhere else, so what was reverted is
    written into the record before it goes.
    """
    kept = repo.checkpoint(f"{item.title} (refused by {checked.refused_by})")
    repo.discard()
    if on_event:
        on_event(
            "engine",
            f"reverted: the {checked.refused_by} refused it after {attempt} attempt(s)",
        )
    return ItemResult(
        item=item,
        outcome=Outcome.REVERTED,
        attempts=attempt,
        checks=checked.checks,
        note=(
            f"the {checked.refused_by} refused this and the correction did "
            f"not fix it:\n{checked.why}"
        ),
        checkpoint=kept or "",
        evidence=[vars(e) for e in ledger.entries],
        noticed=[f"agent: {w}" for w in (done.noticed or [])],
    )


def _blocked(item, attempt, why: str) -> ItemResult:
    return ItemResult(item=item, outcome=Outcome.BLOCKED, attempts=attempt, note=why)
