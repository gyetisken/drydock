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

import re
from dataclasses import dataclass, field
from pathlib import Path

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

# A test reference this program is willing to put on a command line.
# Narrow on purpose: no leading dash, so it cannot become a flag; no
# space, semicolon, quote or redirection, so it cannot become a second
# command; a real suffix, so it is a file rather than an option.
A_TEST = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_./-]*\.(py|js|jsx|ts|tsx|java|go|rb|rs|cs)"
    r"(::[A-Za-z0-9_][A-Za-z0-9_:.\[\]-]*)?$"
)

# Scoping a run to one test is per-runner, and getting it wrong runs the
# whole suite and calls that evidence. Only the one this program can
# spell is attempted; everything else says so.
PYTEST = re.compile(r"\bpytest\b")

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


def _run_a_test(pointer: str, where: Path, test_command: str) -> tuple[str, str]:
    """Run one named test, and say what happened.

    Through the same channel the verifier uses, with the project's own
    command. The pointer has already been validated as a path inside the
    repository; it is passed as an argument, never through a shell.
    """
    from .shell import run as run_command

    code, said = run_command(
        f"{test_command} {pointer}", where, timeout=300, untrusted=True
    )
    tail = "\n".join(_plain(said).strip().splitlines()[-12:])
    return (PASSED if code == 0 else FAILED), tail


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

    if not A_TEST.match(pointer):
        entry.status = NOT_VERIFIED
        entry.detail = "this is not a test reference this program will run"
        return entry

    path = (where / pointer.split("::", 1)[0]).resolve()
    if not path.is_relative_to(where.resolve()) or not path.exists():
        entry.status = NOT_VERIFIED
        entry.detail = "no such test file in this repository"
        return entry

    entry.provenance = _provenance(pointer, diff)
    if not PYTEST.search(test_command or ""):
        entry.status = SELF_REPORTED
        entry.detail = (
            "the engineer names this test and this program cannot scope "
            f"`{test_command or 'the test command'}` to one test, so it "
            "was not run on its own"
        )
        return entry

    entry.status, entry.detail = _run_a_test(pointer, where, test_command)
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
