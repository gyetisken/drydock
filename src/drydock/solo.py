"""One agent, given the task, with the gates still in front of it.

What this replaces is the planning, not the checking.

Measured on bench-report, a multi-file refactor run as FAST: `start` took
253 seconds and $1.01 to read the repository and write a one-item plan,
and the engineer then made 35 Read calls over the 17 files that plan had
already named. Forty per cent of the wall clock went on deriving facts
that were derived again immediately afterwards. The plan was not wrong -
it was detailed and it steered the work - but nothing in it survived
except as something the engineer re-read for itself.

So this path hands the task to one agent and lets it do what a person
would: open the repository, decide what the change is, make it. There is
no planning call, because there is no second worker to plan for.

What is deliberately unchanged is everything after the code exists. The
verifier counts the tests, the inspector reads the diff for tests that
were quietly removed, and the item is committed or reverted. Those are
arithmetic and they are the only reason any of this output can be
believed. The rule this project keeps learning is that the thing which
writes the code must not be the thing that says it may stay, and a
single agent does not change that - it changes who writes the plan, not
who checks the result.

The plan it builds is a real plan with one item in it, rather than a new
code path beside the old one. Everything downstream - the worktree, the
commit, the revert, the retry, the budget, the risk floor, the
confinement - works on items and keeps working, untouched, because what
it is handed is still an item.

This is what a `fast` run does. It was `DRYDOCK_SOLO=1` for as long as
it took to measure, and the measurement is in the paragraph above: the
planning call derived facts the engineer then derived again for itself.
`balanced` and `deep` still plan, because a plan is worth paying for
when being wrong is expensive, and that is what those profiles are for.

The way back is `DRYDOCK_PLANNED=1`, which puts the planning call in
front of the work on every profile. It is kept because one measurement
on one repository is not enough to delete a path that worked for
months, and because the first thing anybody needs when this turns out
to be wrong somewhere nobody looked is a way to run the old thing
without reinstalling anything.
"""

import os

from .detect import Toolchain
from .models import Item, Plan

# How this was turned on while it was an experiment. Still read, and
# still means yes, so a machine that has it set in a shell profile keeps
# working - it just no longer has anything to turn on.
FLAG = "DRYDOCK_SOLO"

# The way back to a planning call before the work, on any profile.
BACK = "DRYDOCK_PLANNED"

# The profile that works this way. The others plan.
ALONE = "fast"

# Long enough to say what the job is, short enough to read in a list.
TITLE = 72


def wanted(profile: str = ALONE) -> bool:
    """Whether this run hands the task to one agent.

    The default for `fast`, and never for `balanced` or `deep`.
    `DRYDOCK_PLANNED=1` turns it off everywhere - the documented way
    back to the path that plans first.
    """
    if _turned_off():
        return False
    return (profile or ALONE).strip().lower() == ALONE


def _turned_off() -> bool:
    """Whether somebody asked for the planning call back.

    Two spellings, because both are things somebody will have typed:
    the flag that turns it on set to `0`, from the months when that was
    how it was switched, and the one that names what it does.
    """
    return os.environ.get(BACK, "") == "1" or os.environ.get(FLAG, "").strip() == "0"


def why_it_planned(profile: str = ALONE) -> str:
    """Why this run planned first, when it did. Empty when it did not.

    So a run that took the other path says which of the two reasons it
    was, rather than leaving somebody to guess whether their flag
    worked.
    """
    if wanted(profile):
        return ""
    if _turned_off():
        return (
            f"{BACK}=1 or {FLAG}=0 is set, so the task was planned before it was worked"
        )
    return (
        f"this run is {profile}, and {profile} plans the work before doing "
        "it. Only fast hands the task straight to one agent."
    )


def _title(task: str) -> str:
    """The task as one line, for the places that show a list of items."""
    said = " ".join((task or "").split())
    if not said:
        return "the task"
    if len(said) <= TITLE:
        return said
    # On a word, so the line does not end mid-word for the sake of a
    # character count nobody chose.
    cut = said[:TITLE].rsplit(" ", 1)[0]
    return (cut or said[:TITLE]) + "..."


def one_item(task: str, chain: Toolchain) -> Plan:
    """The task, as a plan of one item, with no model asked anything.

    `files` is left empty on purpose. A planner names the files it
    expects to be touched and the reviewer reads the diff against that
    list; here nobody has looked yet, and a guessed list would be a
    constraint invented by this function rather than by anyone who read
    the repository. Downstream treats an empty list as "the item named
    none", which is true.
    """
    verify_with = "tests" if (chain.test_command or "").strip() else "build"
    return Plan(
        summary=(
            "One item: the task as it was asked. No plan was written ahead "
            "of the work, so the agent reads the repository and decides the "
            "change in the same sitting. The verifier and the inspector run "
            "after it exactly as they always do."
        ),
        items=[
            Item(
                id=1,
                title=_title(task),
                # The task itself, not a restatement of it. Anything this
                # function added would be a decision nobody made.
                plain=(task or "").strip(),
                rationale=(
                    "The task as asked. This run plans no work ahead of "
                    "doing it, so there is nothing here that was decided "
                    "by somebody who had not read the repository."
                ),
                files=[],
                verify_with=verify_with,
                needs=[],
                removes_tests=False,
                settled=[],
                # Left undecided, so the diff decides. A planner would
                # have answered this; with no planner, the existing rule
                # that reads the diff is the honest fallback.
                worth_looking_at=None,
            )
        ],
    )


def said(chain: Toolchain) -> str:
    """One line for the feed, so a run on this path says so out loud."""
    how = "its tests" if (chain.test_command or "").strip() else "its build"
    return (
        "single agent: the task goes straight to one worker, with no plan "
        f"written first. The change is still verified against {how} and "
        "read for removed tests before it is kept."
    )
