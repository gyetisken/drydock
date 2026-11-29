"""What was asked, and who actually checked it.

A green suite says the suite is green. It does not say the thing somebody
asked for was done, and the two were being reported as though they were
one thing. Measured: a run delivered a refactor whose sixty-three golden
files matched byte for byte, whose thirty-one tests passed, and which
left the setting it was asked to consolidate written down in two files.
Every gate passed. Every gate was right. None of them was asked the
question.

So the engineer says what the evidence is, and this decides what the
evidence is worth. The engineer never writes a status: it supplies a
requirement, a kind and a pointer, and the status is computed here from
what this program could do with that pointer itself. That split is the
whole mechanism - the same one `claims.py` uses on a page, where a
verdict whose quote is not in the facts is downgraded rather than
believed.

Three things this deliberately does not do.

It does not run arbitrary commands. A pointer that is not a test
reference this program can recognise and validate is `not verified`,
which is true, rather than executed because an agent asked for it.

It does not require anything to have failed first. A refactor changes no
behaviour, so every check it could write passes on the untouched tree;
a rule that called that dishonest would be wrong about refactors.

And it does not treat a passing check as proof the requirement was met.
`check passed` says one sentence: this program ran this thing and it
held. Whether the thing was the right thing to run is not something any
program can decide, and the status names are chosen so that nobody reads
more into them than that.
"""

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .parse import read_test_counts

# What this program did with a pointer. Deliberately four, and
# deliberately flat: "check passed" and "self-reported" must not be able
# to read as the same kind of statement.
PASSED = "check passed"
FAILED = "check failed"
SELF_REPORTED = "self-reported"
NOT_VERIFIED = "not verified"

# Where the evidence came from, which is a different question from
# whether it held. A test written by the item that produced it is weaker
# evidence than one that was already here, and both are weaker than a
# check this program owns - but all three can pass.
BY_DRYDOCK = "drydock check"
EXISTING_TEST = "test that was already here"
NEW_TEST = "test written by this item"
BY_AGENT = "the engineer's own account"

# The file half of a test reference, which is the half that goes on a
# command line. Narrow on purpose: no leading dash, so it cannot become
# a flag; no space, semicolon, quote or redirection, so it cannot become
# a second command; a real suffix, so it is a file rather than an option.
A_TEST = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_./-]*\.(py|js|jsx|ts|tsx|mjs|cjs|java|go|rb|rs|cs)$"
)

# The name half, when there is one. A test name is prose - node:test and
# every BDD runner take a sentence - so this is about what is safe to
# hand to a runner rather than what looks like an identifier. It is
# passed as one argument, quoted, and never through a shell.
#
# The first version required the whole pointer to be identifier-shaped,
# so `tests/page.test.js::the truck is named on the page` was rejected
# as "not a test reference this program will run". It was a test
# reference. Measured: seven of a run's nine claims were refused for
# having spaces in them, on a repository whose twenty-three tests all
# passed.
A_NAME = re.compile(r"^[^\x00-\x1f`$;&|<>\\]{1,200}$")

# Scoping a run to one test is per-runner, and getting it wrong runs the
# whole suite and calls that evidence - or runs nothing and calls that
# evidence, which is worse. These are the two this program can spell.
PYTEST = re.compile(r"\bpytest\b")
NODE_TEST = re.compile(r"\bnode\b[^\n]*--test\b")

# Colour, as a test runner writes it. Left in, a green run of four dots
# reaches the record as twenty characters of escape sequence and the
# detail reads as line noise.
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")


def _plain(said: str) -> str:
    """Output with the terminal colour taken out of it."""
    return _COLOUR.sub("", said or "")


@dataclass
class Entry:
    """One requirement, and what is known about it."""

    requirement: str
    kind: str
    pointer: str = ""
    status: str = NOT_VERIFIED
    provenance: str = BY_AGENT
    detail: str = ""

    @property
    def checked(self) -> bool:
        """Whether this program, rather than the engineer, established it."""
        return self.status in (PASSED, FAILED)

    def say(self) -> str:
        where = f" ({self.pointer})" if self.pointer else ""
        return f"{self.requirement}{where} - {self.status}, {self.provenance}"


@dataclass
class Weighed:
    """The ledger for one item."""

    entries: list[Entry] = field(default_factory=list)

    @property
    def failed(self) -> list[Entry]:
        """Checks this program ran and that did not hold.

        The only thing in here that may stop an item. A `self-reported`
        or `not verified` entry is information; refusing work over one
        would be refusing it for being honest about what it could not
        show.
        """
        return [e for e in self.entries if e.status == FAILED]

    def summary(self) -> str:
        """One line per entry, for the item's note and the run record."""
        return "\n".join(f"  - {e.say()}" for e in self.entries)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self.entries:
            out[e.status] = out.get(e.status, 0) + 1
        return out


def _touched(diff: str) -> set[str]:
    """The files this item's diff writes to."""
    return {
        line.split(" b/", 1)[1].strip()
        for line in (diff or "").splitlines()
        if line.startswith("diff --git ") and " b/" in line
    }


def _provenance(pointer: str, diff: str) -> str:
    """Whether the named test was already here or arrived with this item."""
    path = pointer.split("::", 1)[0]
    touched = _touched(diff)
    if path in touched or any(t.endswith("/" + path) for t in touched):
        return NEW_TEST
    return EXISTING_TEST


def _from_the_crew(verdict, report_card) -> list[Entry]:
    """What the verifier and the inspector already established.

    Written by this program, from this program's own results, so the
    ledger is never only the engineer's account of itself. These two
    entries are in every item whether or not the engineer said anything.
    """
    out = [
        Entry(
            requirement="the project still builds and its tests still pass",
            kind="verifier",
            status=PASSED if verdict.passed else FAILED,
            provenance=BY_DRYDOCK,
            detail=verdict.reason,
        )
    ]
    if report_card is not None:
        out.append(
            Entry(
                requirement="no test was removed, skipped or weakened",
                kind="inspector",
                status=PASSED if report_card.clean else FAILED,
                provenance=BY_DRYDOCK,
                detail=report_card.reason,
            )
        )
    return out


def _the_runner(test_command: str, where: Path) -> str:
    """Which runner the project's own test command drives.

    `npm test` says nothing by itself, so the script behind it is read.
    This is the project's own `package.json`, not anything the engineer
    handed us.
    """
    said = test_command or ""
    if PYTEST.search(said):
        return "pytest"
    if NODE_TEST.search(said):
        return "node"
    if re.search(r"\bnpm\b[^\n]*\b(test|run +test)\b", said):
        try:
            scripts = json.loads((where / "package.json").read_text()).get("scripts")
        except (OSError, ValueError, AttributeError):
            return ""
        behind = (scripts or {}).get("test", "") if isinstance(scripts, dict) else ""
        if NODE_TEST.search(behind):
            return "node"
        if PYTEST.search(behind):
            return "pytest"
    return ""


def _just_this_one(runner: str, test_command: str, path: str, name: str) -> str:
    """The command that runs this test and as little else as possible.

    Empty when this program cannot spell it for that runner, which is
    reported rather than guessed at: a command that runs the whole suite
    and is recorded against one requirement is a ledger entry that means
    something it did not check.
    """
    if runner == "pytest":
        # pytest takes `file::name` and the name may contain anything;
        # it is one argument, quoted.
        return f"{test_command} {shlex.quote(path + ('::' + name if name else ''))}"
    if runner == "node":
        # node:test takes files as arguments and names as a pattern.
        # Escaped, because that argument is a regular expression and a
        # test called "total() rounds once" is not one.
        # The reporter is asked for rather than inherited. node picks
        # `spec` or `tap` by itself depending on what it thinks is
        # watching, and `RAN_IT` reads one of them. Measured: the same
        # test, passing, read as `check passed` on a laptop and `not
        # verified` on a CI runner.
        # Flags first, the file last. `--test-name-pattern` after the
        # file is not a flag at all - node hands it to the test file and
        # runs everything, which is how a command that looked scoped ran
        # a whole suite and recorded it against one requirement.
        said = "node --test --test-reporter=tap"
        if name:
            said += f" --test-name-pattern {shlex.quote(re.escape(name))}"
        return f"{said} {shlex.quote(path)}"
    return ""


# What a TAP runner prints for the test it ran. node:test answers a
# pattern that matches nothing by reporting the *file* as one passing
# test - `ok 1 - /path/to/tests/page.test.js`, `# tests 1`, `# pass 1`,
# exit 0 - so counting cannot tell "the named test passed" from "there
# is no such test". The name can.
RAN_IT = "^(?:not )?ok [0-9]+ - {name}"

# And the same thing in the other reporter, in case one is inherited
# after all: `✔ the truck is named on the page` / `✖ ...`.
RAN_IT_SPEC = r"^\s*[✔✖✘]\s*{name}"


def _run_a_test(
    command: str, where: Path, name: str = "", runner: str = ""
) -> tuple[str, str]:
    """Run one named test, and say what happened.

    Through the same channel the verifier uses. Every part of the
    command was either written by this program or quoted as a single
    argument; nothing reaches a shell.

    A runner that found nothing to run is not a passing test. node:test
    answers a pattern that matches nothing by reporting the file itself
    as one passing test, and pytest exits 5 having collected none - both
    of which would otherwise be recorded as `check passed` for a test
    that does not exist. That is the one way this module could lie, so
    it is the one thing it looks for: when a name was asked for, the
    runner has to have printed that name.
    """
    from .shell import run as run_command

    code, said = run_command(command, where, timeout=300, untrusted=True)
    plain = _plain(said)
    tail = "\n".join(plain.strip().splitlines()[-12:])
    ran, failed, _ = read_test_counts(plain)
    # Only the runner that needs it. pytest says "no tests ran" by
    # exiting 5 having collected none, which the next check catches;
    # node:test says it by passing, and only the name can catch that.
    # Either reporter: the one this program asks for, and the one a
    # project's own command may have inherited.
    wanted = re.escape(name)
    said_it = any(
        re.search(shape.format(name=wanted), plain, re.MULTILINE)
        for shape in (RAN_IT, RAN_IT_SPEC)
    )
    if runner == "node" and name and not said_it:
        return NOT_VERIFIED, (
            f"the runner did not report a test called `{name}`, so there is "
            "nothing here that this requirement was checked by.\n" + tail
        )
    if code != 0 and ran == 0 and failed == 0:
        return NOT_VERIFIED, (
            "the runner could not run this on its own, and reported no "
            "result for it.\n" + tail
        )
    return (PASSED if code == 0 and not failed else FAILED), tail


def _weigh_one(raw: dict, where: Path, diff: str, test_command: str) -> Entry:
    """One claim from the engineer, turned into one entry.

    Everything that cannot be established lands on `not verified` with a
    reason, because a status this program cannot defend is worse than no
    status.
    """
    requirement = str(raw.get("requirement") or "").strip()
    kind = str(raw.get("kind") or "").strip().lower()
    pointer = str(raw.get("pointer") or "").strip()
    entry = Entry(
        requirement=requirement or "(the engineer named none)",
        kind=kind,
        # Carried from the start. Dropped here once, and the ledger
        # recorded four checks it had genuinely run without saying
        # which test backed any of them - which is most of what the
        # entry is for, and what the refusal message prints.
        pointer=pointer,
    )

    if kind == "limitation":
        entry.status = NOT_VERIFIED
        entry.provenance = BY_AGENT
        entry.detail = pointer
        return entry

    if kind != "test":
        # Invariants and visual evidence are deliberately not executed
        # yet: their provenance and security models are not written
        # down, and running them because they were asked for is the
        # thing this module exists not to do.
        entry.status = NOT_VERIFIED
        entry.provenance = BY_AGENT
        entry.detail = f"`{kind or 'no kind'}` evidence is not run yet"
        return entry

    where_it_is, _, name = pointer.partition("::")
    if not A_TEST.match(where_it_is) or (name and not A_NAME.match(name)):
        entry.status = NOT_VERIFIED
        entry.detail = "this is not a test reference this program will run"
        return entry

    path = (where / where_it_is).resolve()
    if not path.is_relative_to(where.resolve()) or not path.exists():
        entry.status = NOT_VERIFIED
        entry.detail = "no such test file in this repository"
        return entry

    entry.provenance = _provenance(pointer, diff)
    runner = _the_runner(test_command, where)
    command = _just_this_one(runner, test_command, where_it_is, name)
    if not command:
        # Said rather than run. A suite run in the name of one
        # requirement is a `check passed` that means something else.
        entry.status = SELF_REPORTED
        entry.detail = (
            "the engineer names this test and this program cannot scope "
            f"`{test_command or 'the test command'}` to one test - it does "
            "not recognise the runner - so it was not run on its own"
        )
        return entry

    entry.status, entry.detail = _run_a_test(command, where, name, runner)
    if entry.status == PASSED and not name:
        entry.detail = f"ran {where_it_is}, which holds this test.\n{entry.detail}"
    return entry


def weigh(
    report: dict,
    verdict,
    report_card,
    diff: str,
    where: Path,
    test_command: str = "",
) -> Weighed:
    """The ledger for one item: what the crew checked, then what was claimed.

    `report` is the engineer's own, and `evidence` in it is optional - a
    report without one is an older report and still a valid one.
    """
    entries = _from_the_crew(verdict, report_card)
    claimed = report.get("evidence")
    if isinstance(claimed, list):
        for raw in claimed[:20]:
            if isinstance(raw, dict):
                entries.append(_weigh_one(raw, where, diff, test_command))
    return Weighed(entries=entries)
