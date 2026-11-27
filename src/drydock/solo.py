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

Off unless `DRYDOCK_SOLO=1`. The existing path is what runs otherwise.
"""

import os

from .detect import Toolchain
from .models import Item, Plan

FLAG = "DRYDOCK_SOLO"

# Long enough to say what the job is, short enough to read in a list.
TITLE = 72


def wanted() -> bool:
    """Whether this run takes the single-agent path."""
    return os.environ.get(FLAG, "") == "1"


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
