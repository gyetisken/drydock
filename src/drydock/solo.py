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

This is what every run does now, on every profile. It was
`DRYDOCK_SOLO=1` while it was being measured, then the default for
`fast`, and now there is one execution architecture: `lifecycle.once`,
one agent, with the profile deciding how much correction and review it
gets rather than deciding what the program is. Requirement, in the
words of the person who pays for it: "Use the same execution engine for
FAST and DEEP. Profiles should change policies, not the underlying
architecture."

What the profile still decides: the turn and clock budget, how many
bounded corrections a verified failure gets, whether a reviewer reads
the diff, when anybody looks at the page, and the risk floor that
raises a migration to `deep` whatever was asked for.

The way back is `DRYDOCK_PLANNED=1`, which runs the planning call and
the item loop exactly as they were. It is kept because a path that
worked for months should not be deleted on the strength of the runs
that replaced it, and because the first thing anybody needs when the
new one is wrong somewhere nobody looked is the old one, without
reinstalling anything.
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

# Long enough to say what the job is, short enough to read in a list.
TITLE = 72


def wanted() -> bool:
    """Whether this run is worked by one agent. Yes, unless asked otherwise.

    No profile argument, and that is the architectural point: `fast`
    and `deep` run the same way and differ in what they are allowed to
    spend on it. The one thing that changes this answer is
    `DRYDOCK_PLANNED=1`.

    It took a profile for about a day, while one agent was what `fast`
    meant. What that bought was two architectures to keep working and a
    question every caller had to get right - the office got it wrong
    immediately and ran a deep job on the experimental path.
    """
    return not _turned_off()


def _turned_off() -> bool:
    """Whether somebody asked for the planning call back.

    Two spellings, because both are things somebody will have typed:
    the flag that turns it on set to `0`, from the months when that was
    how it was switched, and the one that names what it does.
    """
    return os.environ.get(BACK, "") == "1" or os.environ.get(FLAG, "").strip() == "0"


def why_it_planned() -> str:
    """Why this run planned first, when it did. Empty when it did not.

    One reason left, and it is somebody's own setting. The profile is
    not a reason any more.
    """
    if wanted():
        return ""
    return (
        f"{BACK}=1 or {FLAG}=0 is set, so this run plans the work before "
        "doing it: the legacy path, with the survey, the planner and the "
        "item loop"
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
