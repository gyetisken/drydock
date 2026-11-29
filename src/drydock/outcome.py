"""What a run came to, in one block, said the same way everywhere.

Three places were telling somebody how a run ended - the end of
`drydock run`, `drydock show`, and the office - and they were telling
them different things. `show` printed findings and risks and never
named the branch. `run` printed the items and never said where the work
was. The office had a board. Nobody printed the one sentence somebody
actually needs, which is whether the change is on their branch yet.

So the answers live here and the three callers render them. `summary`
is the data, as a dict the office can serialise; `block` is the text
the command line prints.

Two things it is careful about. Where the work is comes from
`deliver.standing`, which asks git - not from the run record, which can
only say what the run did and not what happened to the repository
afterwards. And the counts never collapse `check passed` into
`self-reported`: a run that checked nothing and a run that checked
everything used to print the identical last line.
"""

import textwrap

from .evidence import FAILED, NOT_VERIFIED, PASSED, SELF_REPORTED, _plain

# How a run reads at a glance, from its items. Not a fifth outcome
# invented here: these are the four `Outcome` values, counted.
ORDER = ("done", "reverted", "skipped", "blocked")


def _files(run) -> list[str]:
    """Every file the run's items changed, in the order they were touched."""
    seen: list[str] = []
    for result in run.results:
        for name in result.files_changed or []:
            if name not in seen:
                seen.append(name)
    return seen


def _items(run) -> dict[str, int]:
    out: dict[str, int] = {}
    for result in run.results:
        key = result.outcome.value
        out[key] = out.get(key, 0) + 1
    return out


def _checks(run) -> list[dict]:
    """The last word on each named check, across the whole run.

    The last rather than every one: an item that failed its tests, was
    retried and passed them has two results for `tests`, and reporting
    both reads as a half-failure when the run ended green.
    """
    last: dict[str, dict] = {}
    for result in run.results:
        for check in result.checks or []:
            last[check.name] = {
                "name": check.name,
                "passed": check.passed,
                # Colour taken out: a build's tail reaches the office as
                # twenty characters of escape sequence per word, and the
                # page shows them.
                "detail": _plain(check.detail)[:200],
            }
    return list(last.values())


def _evidence(run) -> dict[str, int]:
    """What was asked of this run and who established it, counted."""
    held: dict[str, int] = {}
    for result in run.results:
        for line in result.evidence or []:
            status = str(line.get("status", "")) or NOT_VERIFIED
            held[status] = held.get(status, 0) + 1
    return held


def _reading(run, where) -> tuple[str, str]:
    """The command that shows the change itself.

    Offered before accepting rather than after, because reading the diff
    is the step between "it says it worked" and agreeing that it did,
    and the command line had no answer to "show me what it did".
    """
    return (
        f"git -C {run.repo} diff {where.onto}...{where.branch}",
        "read the change",
    )


def _next(run, where) -> list[tuple[str, str]]:
    """What somebody can do about this run now, as commands.

    Taken from where the work actually is. Offering `accept` for a run
    that has already been accepted, or for one whose branch is gone, is
    how a tool teaches somebody not to read what it prints.
    """
    from .deliver import ACCEPTED, GONE, WAITING

    mine = f"--run {run.id}"
    again = (f"drydock show {mine}", "print this again")
    if where.state == WAITING:
        return [
            _reading(run, where),
            (f"drydock accept {mine}", f"put it on {where.onto}"),
            (f"drydock discard {mine}", "throw the branch away"),
            again,
        ]
    if where.state == ACCEPTED and where.branch:
        return [
            (f"drydock discard {mine}", "the work is merged; remove the branch"),
            again,
        ]
    if where.state == GONE:
        return [again]
    return [again]


def summary(run) -> dict:
    """Everything a caller needs to report how a run ended."""
    from .deliver import standing

    where = standing(run)
    items = _items(run)
    return {
        "id": run.id,
        "task": run.task,
        "repo": run.repo,
        "branch": run.branch,
        "state": where.state,
        "where": where.say(),
        "onto": where.onto,
        "items": items,
        "items_done": items.get("done", 0),
        "items_total": len(run.plan.items) if run.plan else len(run.results),
        "files": _files(run),
        "checks": _checks(run),
        "evidence": _evidence(run),
        # What was measured about the worker's boundary when this ran.
        # Empty on a run from before it was measured, which is not the
        # same as a run where it did not hold.
        "boundary": run.boundary,
        "next": [{"command": c, "why": w} for c, w in _next(run, where)],
    }


def _one_line_items(items: dict[str, int], total: int) -> str:
    said = [f"{items[k]} {k}" for k in ORDER if items.get(k)]
    said += [f"{v} {k}" for k, v in items.items() if k not in ORDER]
    return f"{', '.join(said) or 'nothing worked'} of {total} item(s)"


def _one_line_checks(checks: list[dict]) -> str:
    if not checks:
        return "none were run"
    bad = [c["name"] for c in checks if not c["passed"]]
    good = [c["name"] for c in checks if c["passed"]]
    said = []
    if good:
        said.append(f"{', '.join(good)} passed")
    if bad:
        said.append(f"{', '.join(bad)} FAILED")
    return "; ".join(said)


def _one_line_evidence(held: dict[str, int]) -> str:
    if not held:
        return "nothing was claimed"
    order = [PASSED, FAILED, SELF_REPORTED, NOT_VERIFIED]
    said = [f"{held[k]} {k}" for k in order if held.get(k)]
    said += [f"{v} {k}" for k, v in held.items() if k not in order]
    return ", ".join(said)


def block(run, width: int = 78) -> str:
    """The run's outcome as the command line prints it."""
    said = summary(run)
    files = said["files"]
    shown = ", ".join(files[:4])
    if len(files) > 4:
        shown += f" (+{len(files) - 4} more)"
    rows = [
        ("task", said["task"]),
        ("project", said["repo"]),
        ("work", said["where"]),
        ("items", _one_line_items(said["items"], said["items_total"])),
        ("files", shown or "none changed"),
        ("checks", _one_line_checks(said["checks"])),
        ("evidence", _one_line_evidence(said["evidence"])),
    ]
    if said["boundary"]:
        rows.append(("boundary", said["boundary"]))
    out = [f"run {said['id']}"]
    for label, value in rows:
        # Wrapped rather than cut off. A truncated path does not say
        # which checkout the work is in, and a truncated task does not
        # say what was asked - which are the two things somebody reads
        # this block for.
        out += textwrap.wrap(
            value or "-",
            width=width,
            initial_indent=f"  {label:<9} ",
            subsequent_indent=" " * 12,
            # Neither of these for the same reason: a path, a branch
            # name and a filename are one thing each, and splitting one
            # across two lines makes it something nobody can copy.
            break_long_words=False,
            break_on_hyphens=False,
        ) or [f"  {label:<9} -"]
    out.append("")
    out.append("  next")
    # The widest command decides the column. A `git -C <long path>` line
    # is longer than anything beside it, and padding everything to its
    # length put the reasons off the edge of the terminal.
    room = min(max((len(s["command"]) for s in said["next"]), default=0), width - 24)
    for step in said["next"]:
        if len(step["command"]) + len(step["why"]) + 6 > width:
            out.append(f"    {step['command']}")
            out.append(f"      {step['why']}")
        else:
            out.append(f"    {step['command']:<{room}}  {step['why']}")
    return "\n".join(out)
