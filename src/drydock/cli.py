"""Command line.

drydock survey --repo PATH --task "..."
drydock plan                  uses the most recent run
drydock show
"""

import argparse
import sys
import textwrap
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

from . import deliver, lifecycle, money, outcome, solo
from .analyst import baseline, survey
from .detect import detect, installed, is_empty
from .engines import stop_workers
from .orchestrate import execute
from .planner import plan
from .policy import Policy
from .run import Run, event_printer
from .skills import builtin as skills_dir
from .skills import discover, load


def _wrap(text: str, indent: str = "      ") -> str:
    return textwrap.fill(
        text, width=96, initial_indent=indent, subsequent_indent=indent
    )


SKILLS = skills_dir()


def _chosen_skills(names: list[str] | None, chain=None) -> list:
    """Load the bodies of the skills that were asked for, and only those."""
    available = discover(SKILLS) if SKILLS.exists() else []
    if not names:
        return []
    by_name = {s.name: s for s in available}
    missing = [n for n in names if n not in by_name]
    if missing:
        raise SystemExit(
            f"no skill named {', '.join(missing)}. "
            f"Installed: {', '.join(by_name) or 'none'}"
        )
    picked = [load(by_name[n]) for n in names]
    if chain:
        for skill in picked:
            if not skill.fits(chain.language, chain.build_tool):
                print(
                    f"  note: skill '{skill.name}' is written for "
                    f"{', '.join(skill.applies_to)}, this repo is "
                    f"{chain.language}/{chain.build_tool}"
                )
    return picked


def _cmd_skills(args) -> int:
    available = discover(SKILLS) if SKILLS.exists() else []
    if not available:
        print("no skills installed")
        return 0
    for skill in available:
        applies = f"  [{', '.join(skill.applies_to)}]" if skill.applies_to else ""
        print(f"{skill.name}{applies}")
        print(_wrap(skill.description, "    "))
    print(
        f"\n{len(available)} skills, frontmatter only. A body is read when it is chosen."
    )
    return 0


def _decide_profile(run, asked: str) -> Policy:
    """The policy for this run, resolved the way the application resolves it.

    One place, so the CLI and the application cannot drift. What was
    asked for, what the task's own risk floor raised it to, and the
    result are all written onto the record: a run that says only
    "balanced" cannot answer whether somebody chose that or the floor
    did.

    Raised, never lowered. A task that names a migration, an
    authorization change, money or data removal is not allowed to take
    the cheap road however it was requested.
    """
    from .policy import at_least, floor_for, of
    from .settings import Settings

    wanted = (asked or Settings.load().profile or "").strip().lower()
    raised = floor_for(run.task)
    policy = at_least(of(wanted), raised.floor)
    run.profile_asked = wanted
    run.profile_used = policy.profile
    run.profile_floor = raised.why if policy.profile != wanted else ""
    return policy


def _policy_of(run) -> Policy:
    """The policy a later stage of the same run must use.

    Read off the record rather than resolved again, so `plan` and `run`
    cannot disagree with the `survey` that decided it - and so a change
    to the person's settings halfway through a run does not change the
    run.
    """
    from .policy import of

    if run.profile_used:
        return of(run.profile_used)
    # A record written before this was kept. Resolve it the same way
    # rather than silently falling back to the default.
    return _decide_profile(run, "")


def _say_profile(run, policy) -> None:
    if run.profile_floor:
        print(
            f"profile: {policy.profile} (asked for {run.profile_asked or 'default'}; "
            f"raised because {run.profile_floor})"
        )
    else:
        print(f"profile: {policy.profile}")


class Fault(Exception):
    """Something the person can fix, said in a sentence.

    Kept apart from every other exception on purpose. An expected
    failure - a path that is not there, a task that is empty - should
    read as an answer, and a programming error should still arrive with
    its traceback, because a stack is the only thing that locates one.
    Catching everything here would hide the second kind behind a polite
    sentence, which is how a bug becomes a mystery.
    """


def _a_repository(raw: str | None) -> Path:
    """The project to work in, or a sentence saying why there is not one.

    Checked before anything else happens. A missing path used to reach
    the code that starts a worker and die there with `TypeError:
    expected str, bytes or os.PathLike object, not NoneType`, having
    first written a run record for a job that could never begin -
    measured, five junk records from five mistyped paths.
    """
    if not raw or not str(raw).strip():
        raise Fault("name the project with --repo /path/to/it")
    where = Path(str(raw)).expanduser()
    try:
        where = where.resolve()
    except OSError as exc:
        raise Fault(f"that path cannot be read: {exc}") from None
    if not where.exists():
        raise Fault(f"there is nothing at {where}")
    if not where.is_dir():
        raise Fault(f"{where} is a file, not a project directory")
    if not (where / ".git").exists():
        raise Fault(
            f"{where} is not a git repository. drydock commits every change "
            "and reverts the ones that fail, so it needs one.\n"
            f"  git -C {where} init"
        )
    return where


def _the_run(run_id: str | None):
    """A run by id, or the most recent one, or a sentence.

    A mistyped id used to arrive as `FileNotFoundError` naming a path
    inside `~/.drydock`, which tells somebody nothing they can act on.
    """
    if not run_id:
        return Run.latest()
    try:
        return Run.load(run_id)
    except FileNotFoundError:
        raise Fault(
            f"there is no run called {run_id}. `drydock show` with no --run "
            "prints the most recent one."
        ) from None


def _a_task(raw: str | None) -> str:
    """What was asked, or a sentence saying nothing was."""
    said = (raw or "").strip()
    if not said:
        raise Fault('say what to do: drydock do --repo <path> "fix the ..."')
    return said


def _cmd_survey(args) -> int:
    repo = _a_repository(getattr(args, "repo", None))
    args.task = _a_task(getattr(args, "task", None))
    chain = detect(repo)
    skills = _chosen_skills(args.skill, chain)
    run = Run.start(repo, args.task, [s.name for s in skills])
    run.budget = args.budget
    policy = _decide_profile(run, getattr(args, "profile", "") or "")
    _say_profile(run, policy)
    print(f"{chain.build_tool} / {chain.language}")
    if skills:
        print(f"skills: {', '.join(s.name for s in skills)}")

    print("\nmeasuring the repository as it stands")
    run.baseline = baseline(repo, chain)
    b = run.baseline
    print(
        f"  build {'ok' if b.builds else 'FAILED'}, "
        f"{b.tests_run} tests, {b.tests_failed} failing, {b.tests_skipped} skipped"
    )
    if not b.green:
        print("  the suite is not green; nothing after this can be called a regression")
    run.save()

    if solo.wanted():
        return _read_and_plan_in_one(run, repo, chain, skills, policy, args)

    print("\nsurveying")
    began = time.monotonic()
    run.inventory, usage = survey(
        repo,
        args.task,
        b,
        skills,
        event_printer(),
        model=args.model,
        budget=run.left if run.budget else 0.0,
    )
    run.spend(usage, station="analyst", seconds=time.monotonic() - began)
    run.save()

    print(f"\n{len(run.inventory.findings)} findings, {len(run.inventory.risks)} risks")
    print(_spend(run))
    return 0


def _by_station(run) -> str:
    """What each station took, for the end of a stage.

    Time and call count by default. The money is measured and on the
    record either way; see `money.py` for why it is not here.
    """
    held = run.by_station()
    if not held:
        return ""
    widest = max(len(name) for name in held)
    lines = [
        f"  {name:<{widest}}  " + money.took(v["calls"], v["seconds"], v["dollars"])
        for name, v in held.items()
    ]
    return "\n".join(lines)


def _spend(run) -> str:
    """The line that names a run at the end of a stage."""
    note = ""
    if money.shown():
        cached = run.tokens_cached
        saved = cached / 1e6 * 5 * 0.9 if cached else 0.0
        if cached:
            note = f" ({cached:,} tokens came from cache, saving about ${saved:.2f})"
    return f"run {run.id}{money.spent(run.cost)}{note}"


def _read_and_plan_in_one(run, repo, chain, skills, policy, args) -> int:
    """Read the repository, decide, and plan - in one call.

    What the four stations produced between them, from one worker with
    the repository in front of it. `start.begin` has been the
    application's default for a while and the command line never called
    it, so a `fast` run on the command line paid for an Analyst pass
    whose findings the Engineer then re-derived: measured on run
    20261124-153354, 227 seconds and $1.00 of a 497-second, $2.22 run,
    on a five-file repository, after which the Engineer read the same
    five files again.

    Nothing after the code exists is folded in. The verifier, the
    inspector and the gates stay where they are, for the reason
    `start.py` gives: the thing that writes the code must not be the
    thing that says it may stay.

    `balanced` and `deep` are untouched and still survey, because the
    survey is a separate reading by somebody whose whole job is to read
    - which is worth paying for when being wrong is expensive, and is
    what those profiles are for.
    """
    from .detect import count, has_a_face
    from .start import begin

    # One agent, on every profile. What the profile changes is what it
    # may spend and how much correction it gets, not which architecture
    # runs it. `DRYDOCK_PLANNED=1` is the way back.
    if solo.wanted():
        return _one_agent(run, repo, chain, policy)

    empty = is_empty(chain)
    wanted_a_look = has_a_face(repo, run.task)
    print("\nreading, deciding and planning in one call")
    began = time.monotonic()
    started, usage = begin(
        repo,
        run.task,
        empty=empty,
        looked_at=wanted_a_look,
        # Half a second of reading this process can do itself, so a
        # worker does not spend turns on it.
        known=installed() if empty else "",
        skills=skills,
        on_event=event_printer(),
        budget=run.left if run.budget else 0.0,
        engine=run.engine,
        model=args.model or run.model,
    )
    run.spend(usage, station="start", seconds=time.monotonic() - began)

    run.inventory = started.inventory(
        chain,
        source_files=count(repo, chain.source_glob) if chain.source_glob else 0,
        test_files=count(repo, chain.test_glob) if chain.test_glob else 0,
    )
    # The request written out, and what was read into it that nobody
    # said. Stored beside the request rather than folded into it: the
    # request is what the work is judged against.
    run.expanded = started.brief
    run.assumptions = list(started.assumptions)
    # Only when a look was asked for. `direction` is a required field, so
    # a worker told not to direct one still has to put something there -
    # and what it puts there is a paragraph explaining why it is not.
    if wanted_a_look:
        run.direction = started.direction
    run.plan = started.plan
    run.save()

    print(f"\n{run.plan.summary}\n")
    for item in run.plan.items:
        print(f"  {item.id:>2}. {item.title}   [{item.verify_with}]")
        print(_wrap(item.rationale))
        print(f"      files: {', '.join(item.files[:4])}")
        print()
    print(f"{len(run.plan.items)} items   {_spend(run)}")
    said = _by_station(run)
    if said:
        print(said)
    print("\n`drydock run` works the plan. `drydock plan --again` plans it over.")
    return 0


def _one_agent(run, repo, chain, policy) -> int:
    """The experimental path: no planning call, one worker, same gates.

    Everything here is arithmetic. The plan is the task, the inventory is
    what `detect` already measured and what counting files already
    found, and no model is asked anything until `drydock run` starts the
    one worker that does the job.

    It writes the same run record the planned path writes, so `drydock
    run`, the office, the retries, the budget and the record all work on
    it without knowing which path produced it.
    """
    from .detect import count
    from .models import Inventory

    print("\n" + solo.said(chain))
    run.plan = solo.one_item(run.task, chain)
    run.inventory = Inventory(
        build_tool=chain.build_tool,
        language=chain.language,
        test_command=chain.test_command,
        build_command=chain.build_command,
        source_files=count(repo, chain.source_glob) if chain.source_glob else 0,
        test_files=count(repo, chain.test_glob) if chain.test_glob else 0,
        # Empty on purpose, and not the same as "nothing was found".
        # Nobody was asked to read this repository, so there is nothing
        # here that anybody read.
        findings=[],
        risks=[],
    )
    run.save()
    item = run.plan.items[0]
    print(f"\n  {item.id:>2}. {item.title}   [{item.verify_with}]")
    print(f"\n1 item   {_spend(run)}  (no planning call was made)")
    print("\n`drydock run` works it.")
    return 0


def _cmd_do(args) -> int:
    """Read, plan and work it, in one command.

    Nothing new underneath: it validates, then calls the same two
    functions `survey` and `run` already are. The reason it exists is
    that trying drydock meant learning three commands and carrying a
    run id between them, which is two more than anybody will do before
    deciding whether the thing is worth using.
    """
    repo = _a_repository(getattr(args, "repo", None))
    args.task = _a_task(getattr(args, "task", None))
    args.repo = str(repo)

    # Which of the two paths this run takes, said before it starts. A
    # `fast` run hands the task to one agent; anything else plans it
    # first, and so does `DRYDOCK_PLANNED=1`. Without this line a run
    # that was raised to deep by its own risk floor looks identical to
    # one that chose it.
    from .policy import at_least, floor_for, of
    from .settings import Settings

    raised = floor_for(args.task)
    policy = at_least(
        of(getattr(args, "profile", "") or Settings.load().profile), raised.floor
    )
    # The risk floor, said out loud. It is the one thing that still
    # changes how a run is treated without anybody asking for it, and
    # the architecture it runs on is the same either way.
    if raised:
        print(
            f"\nprofile: {policy.profile}, raised because this names "
            f"{raised.why}. One agent either way; a raised run gets more "
            "correction and the diff is read."
        )
    why = solo.why_it_planned()
    if why:
        print(f"\n{why}")

    said = _cmd_survey(args)
    if said:
        return said
    run = Run.latest()
    if not run.plan or not run.plan.items:
        print("\nnothing to work: no plan was produced.")
        return 1
    args.run = run.id
    return _cmd_run(args)


def _cmd_plan(args) -> int:
    run = _the_run(args.run)
    if not run.inventory:
        raise SystemExit("that run has no survey yet")
    repo = Path(run.repo)
    policy = _policy_of(run)
    # Planning twice costs what planning costs. I did it by accident on
    # run 20261124-153354 - two planner calls, $0.38 and $0.15, and the
    # second one's plan is the one that ran. Nothing stopped it and
    # nothing would have said so afterwards if the station lines had not
    # just started being written down.
    if run.plan and not getattr(args, "again", False):
        print(
            f"run {run.id} already has a plan of {len(run.plan.items)} item(s). "
            "Pass --again to plan it over, which costs another planner call, "
            "or `drydock run` to work the plan it has."
        )
        return 0

    _say_profile(run, policy)
    print(f"planning: {run.task}\n")
    began = time.monotonic()
    run.plan, usage = plan(
        repo,
        run.task,
        run.inventory,
        run.baseline,
        _chosen_skills(run.skills),
        event_printer(),
        # The policy the survey settled. Without this the planner is
        # told the default's item range whatever the person chose, which
        # is how a `fast` run was planned as `balanced`.
        policy=policy,
    )
    run.spend(usage, station="planner", seconds=time.monotonic() - began)
    run.save()

    print(f"\n{run.plan.summary}\n")
    for item in run.plan.items:
        print(f"  {item.id:>2}. {item.title}   [{item.verify_with}]")
        print(_wrap(item.rationale))
        print(f"      files: {', '.join(item.files[:4])}")
        print()
    print(f"{len(run.plan.items)} items   {_spend(run)}")
    return 0


MARK = {"done": "ok", "reverted": "REVERTED", "blocked": "BLOCKED", "skipped": "--"}


def _cmd_run(args) -> int:
    run = _the_run(args.run)
    if not run.plan:
        raise Fault("that run has no plan yet. `drydock plan` makes one.")

    def on_item(item, phase):
        if phase == "start":
            print(f"\n{item.id:>2}. {item.title}")
        else:
            print(f"    -> {MARK.get(phase, phase)}")

    # A deadline, when one was asked for. The same two halves the
    # application uses: the workers of this run are ended, and the flag
    # stops anything else being started - a retry, a restart of a worker
    # that was just terminated, a split, the next wave.
    _say_profile(run, _policy_of(run))

    out_of_time = {"yes": False}
    clock = None
    if getattr(args, "minutes", 0):

        def times_up() -> None:
            out_of_time["yes"] = True
            stopped = stop_workers(Path(run.repo))
            print(f"\n  the {args.minutes:g} minutes are up; {stopped} worker(s) ended")

        clock = threading.Timer(args.minutes * 60, times_up)
        clock.daemon = True
        clock.start()

    try:
        if lifecycle.takes_it(run):
            # One agent owns the task. No survey, no planner, no item
            # decomposition, no second worker: the session, the gates,
            # and a bounded correction in the same session if a gate
            # refuses. `DRYDOCK_PLANNED=1` runs the loop below instead.
            run = lifecycle.once(
                run,
                policy=_policy_of(run),
                engine=run.engine,
                model=args.model or run.model,
                on_event=event_printer("      "),
                on_item=on_item,
                should_stop=lambda: out_of_time["yes"],
            )
            print(f"\n{outcome.block(run)}\n")
            print(_spend(run))
            said = _by_station(run)
            if said:
                print(said)
            return 0
        run = execute(
            run,
            stop_after=args.items,
            on_event=event_printer("      "),
            on_item=on_item,
            should_stop=lambda: out_of_time["yes"],
            # The same policy the application passes. Without it
            # `execute` fell back to `of(None)`, which is `balanced`, so
            # every CLI run ignored the chosen profile: measured on run
            # 20261124-142030, which was asked for `fast` and reviewed
            # the diff because `balanced` does.
            policy=_policy_of(run),
        )
    finally:
        if clock is not None:
            clock.cancel()

    print()
    for result in run.results:
        print(
            f"  {result.item.id:>2}. {MARK[result.outcome.value]:<9} {result.note[:70]}"
        )
    print(f"\n{outcome.block(run)}\n")
    print(_spend(run))
    said = _by_station(run)
    if said:
        print(said)
        split = run.phases()
        for label, which in (
            ("before any code", "preparation"),
            ("working", "execution"),
        ):
            part = split[which]
            print(
                f"  {label:<16}  "
                + money.took(part["calls"], part["seconds"], part["dollars"])
            )
    return 0


def _watch_parent(pid: int) -> None:
    """End this process when the one that started it goes.

    The desktop bundle starts the office as a child and stops it on
    quit, which works when it is quit. It does not work when it is force
    quit or crashes: `applicationWillTerminate` never runs and the
    server is left behind, holding its port, with no window in front of
    it. Measured by killing the app with a signal it cannot handle - one
    orphan every time.

    So the child watches too. Signal 0 asks whether a process exists
    without sending anything.
    """
    import os
    import threading
    import time

    def wait() -> None:
        while True:
            time.sleep(1)
            try:
                os.kill(pid, 0)
            except (OSError, ProcessLookupError):
                os._exit(0)

    threading.Thread(target=wait, daemon=True).start()


def _cmd_app(args) -> int:
    """Open the application."""
    import uvicorn

    if getattr(args, "quit_with", 0):
        _watch_parent(args.quit_with)
    print(f"drydock at http://127.0.0.1:{args.port}")
    uvicorn.run(
        "drydock.web:app", host="127.0.0.1", port=args.port, log_level="warning"
    )
    return 0


def _cmd_doctor(args) -> int:
    """Everything drydock needs from this machine, before anything is spent.

    Exits non-zero when something required is missing, so it can be the
    first line of a setup script as well as something to read.
    """
    from . import doctor

    checks = doctor.everything()
    print("\nwhat drydock needs from this machine\n")
    print(doctor.report(checks))
    return 0 if doctor.ready(checks) else 1


def _cmd_setup(args) -> int:
    """First-time setup. The same questions `doctor` asks, with somebody
    in front of them and an offer to start the logins."""
    from . import setup

    return setup.walk()


def _cmd_show(args) -> int:
    """A run, read back: how it ended, then what it was working from.

    The block first, because the question somebody opens this to answer
    is whether the change is on their branch - and that used not to be
    printed anywhere at all. Empty sections are left out rather than
    printed as a heading and a zero: a fast run has no findings and no
    risks by design, and three empty headings made it look broken.
    """
    run = _the_run(args.run)
    print(outcome.block(run))

    asked = [
        f"  - {line.get('requirement', '')[:88]}\n      {line.get('status', '')}"
        f", {line.get('provenance', '')}"
        + (f" ({line['pointer']})" if line.get("pointer") else "")
        for result in run.results
        for line in result.evidence or []
    ]
    if asked:
        print("\nWHAT WAS ASKED, AND WHO CHECKED IT")
        print("\n".join(asked))

    if run.baseline:
        print(
            f"\nbefore the run: {run.baseline.tests_run} tests, "
            f"{run.baseline.tests_failed} failing"
        )
    if run.inventory and run.inventory.findings:
        print(f"\nFINDINGS ({len(run.inventory.findings)})")
        for f in run.inventory.findings:
            print(_wrap(f, "  - ")[:400])
    if run.inventory and run.inventory.risks:
        print(f"\nRISKS ({len(run.inventory.risks)})")
        for r in run.inventory.risks:
            print(_wrap(r, "  ! ")[:400])
    if run.plan and len(run.plan.items) > 1:
        print(f"\nPLAN ({len(run.plan.items)} items)")
        for item in run.plan.items:
            print(f"  {item.id:>2}. {item.title}")
    if money.shown():
        print(f"\n${run.cost:.2f}")
    return 0


def _agreed(question: str, assume_yes: bool) -> bool:
    """Whether somebody said yes to this, out loud.

    `--yes` is the only way through without a terminal. A pipeline that
    answers for the person is the thing this guards against: both of
    these change a branch they did not ask to be changed, and one of
    them deletes work.
    """
    if assume_yes:
        print(f"{question} --yes was passed.")
        return True
    if not sys.stdin.isatty():
        print(
            f"{question}\n  Nothing was done: there is nobody here to ask. "
            "Pass --yes to mean it."
        )
        return False
    try:
        said = input(f"{question} [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\nnothing was done.")
        return False
    return said in ("y", "yes")


def _cmd_accept(args) -> int:
    """Put a run's work on the branch it came from, if somebody says so.

    The plan is printed first and git is asked again inside `accept`, so
    what is agreed to and what happens are the same thing even if the
    tree changed in between. Nothing is pushed, nothing is opened, and
    the run's branch stays where it is afterwards.
    """
    run = _the_run(args.run)
    plan = deliver.accepting(run)
    print(f"run {run.id}")
    print(_wrap(run.task, "  "))
    print(plan.say())
    if not plan.ok:
        return 1
    if not _agreed("Merge this?", args.yes):
        return 1
    ok, said = deliver.accept(run)
    print(f"\n{said}")
    return 0 if ok else 1


def _cmd_discard(args) -> int:
    """Delete a run's branch, if somebody says so.

    What is lost is printed before the question, because the commits on
    that branch are not anywhere else.
    """
    run = _the_run(args.run)
    plan = deliver.discarding(run)
    print(f"run {run.id}")
    print(_wrap(run.task, "  "))
    print(plan.say())
    if not plan.ok:
        return 1
    question = (
        "Delete it? The commits above are not anywhere else."
        if plan.destroys
        else "Delete it?"
    )
    if not _agreed(question, args.yes):
        return 1
    ok, said = deliver.discard(run)
    print(f"\n{said}")
    return 0 if ok else 1


def refresh_skills(which: str | None, about: str, write: bool, model: str) -> None:
    """Check packaged knowledge against what is current, and say what moved.

    Skills do not fail when they go out of date. They produce confidently
    dated work, which is worse, because nothing reports it. So the check is
    deliberate and periodic rather than something anyone is expected to
    notice.
    """
    import tempfile
    from datetime import datetime

    from .scout import as_note, check

    installed = discover(SKILLS) if SKILLS.exists() else []
    if which:
        installed = [s for s in installed if s.name == which]
        if not installed:
            raise SystemExit(f"no skill named {which}")

    today = datetime.now().strftime("%Y-%m-%d")
    spent = 0.0

    with tempfile.TemporaryDirectory(prefix="drydock-scout-") as scratch:
        for skill in installed:
            subject = about or skill.description
            print(f"\n{skill.name}  —  checking against: {subject}")
            body = (skill.path / "SKILL.md").read_text()
            changes, summary, dollars = check(
                body,
                subject,
                today,
                Path(scratch),
                model=model,
                on_event=lambda kind, text: print(f"    {kind}: {text[:90]}"),
            )
            spent += dollars

            worth = [c for c in changes if c.kind in ("wrong", "missing")]
            print(f"  {summary[:300]}")
            for change in changes:
                mark = {"wrong": "✗", "missing": "+", "confirmed": "✓"}.get(
                    change.kind, "·"
                )
                print(f"  {mark} {change.what[:140]}")
                print(f"      {change.source}")

            if write and worth:
                note = as_note(changes, subject, today)
                with (skill.path / "SKILL.md").open("a") as out:
                    out.write(note)
                print(f"  written into {skill.path / 'SKILL.md'}")
            elif worth:
                print("  not written. Pass --write to put these in the skill.")

    print(f"\nchecked {len(installed)} skill(s){money.spent(spent)}")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="drydock")
    sub = parser.add_subparsers(dest="command", required=True)

    d = sub.add_parser("do", help="read, plan and work it, in one command")
    d.add_argument("task", help="what to do, in a sentence")
    d.add_argument("--repo", required=True)
    d.add_argument("--skill", action="append")
    d.add_argument("--budget", type=float, default=0.0)
    d.add_argument("--model")
    d.add_argument("--profile", choices=["fast", "balanced", "deep"])
    d.add_argument("--items", type=int, help="stop after this many items")
    d.add_argument(
        "--minutes", type=float, default=0.0, help="end the run after this long"
    )
    d.set_defaults(func=_cmd_do, run=None, again=False)

    s = sub.add_parser("survey", help="measure the repository and look around")
    s.add_argument("--repo", required=True)
    s.add_argument("--task", required=True)
    s.add_argument(
        "--skill",
        action="append",
        help="a skill to bring to this job; repeat for several",
    )
    s.add_argument(
        "--budget",
        type=float,
        default=0.0,
        help="dollars this run may spend; it stops rather than exceeding it",
    )
    s.add_argument("--model", help="override the model for the survey")
    s.add_argument(
        "--profile",
        choices=["fast", "balanced", "deep"],
        help="how much ceremony this run gets; the stored setting otherwise. "
        "Raised, never lowered: a task that names a migration, an "
        "authorization change, money or data removal is not allowed to run "
        "as fast",
    )
    s.set_defaults(func=_cmd_survey)

    p = sub.add_parser("plan", help="turn the survey into an ordered list of changes")
    p.add_argument("--run")
    p.add_argument(
        "--again",
        action="store_true",
        help="plan a run that already has a plan, which costs another planner call",
    )
    p.set_defaults(func=_cmd_plan)

    r = sub.add_parser("run", help="work the plan, one item at a time")
    r.add_argument("--run")
    r.add_argument("--items", type=int, help="stop after this many items")
    r.add_argument(
        "--minutes",
        type=float,
        default=0.0,
        help="end the run after this many minutes, whatever it is doing",
    )
    r.set_defaults(func=_cmd_run)

    t = sub.add_parser("app", help="open the application")
    t.add_argument("--port", type=int, default=8400)
    t.add_argument(
        "--quit-with",
        type=int,
        default=0,
        metavar="PID",
        help="end when this process does, for a wrapper that may be force quit",
    )
    t.set_defaults(func=_cmd_app)

    c = sub.add_parser(
        "refresh", help="check a skill against what is current and update it"
    )
    c.add_argument("skill", nargs="?", help="which skill; all of them if omitted")
    c.add_argument("--about", default="", help="what to check it against")
    c.add_argument("--write", action="store_true", help="write the findings in")
    c.add_argument("--model", default="opus")
    c.set_defaults(func=lambda a: refresh_skills(a.skill, a.about, a.write, a.model))

    k = sub.add_parser("skills", help="list installed skills")
    k.set_defaults(func=_cmd_skills)

    a = sub.add_parser("accept", help="merge a run's work onto your branch")
    a.add_argument("--run")
    a.add_argument("--yes", action="store_true", help="do not ask")
    a.set_defaults(func=_cmd_accept)

    x = sub.add_parser("discard", help="delete a run's branch")
    x.add_argument("--run")
    x.add_argument("--yes", action="store_true", help="do not ask")
    x.set_defaults(func=_cmd_discard)

    w = sub.add_parser("show", help="print a run")
    w.add_argument("--run")
    w.set_defaults(func=_cmd_show)

    k = sub.add_parser("doctor", help="check this machine can run drydock")
    k.set_defaults(func=_cmd_doctor)

    u = sub.add_parser("setup", help="first-time setup, step by step")
    u.set_defaults(func=_cmd_setup)

    args = parser.parse_args()

    # Somebody who has never run setup is told it exists, once, before
    # whatever they typed. Not a redirect: the command still runs, and
    # `doctor` and `setup` themselves are left alone.
    if getattr(args, "command", "") not in ("setup", "doctor"):
        from . import setup as _setup

        if _setup.wanted():
            print(
                "\nFirst time here? `drydock setup` walks through what this "
                "machine needs.\n"
            )

    if hasattr(args, "model"):
        from .settings import Settings

        args.model = args.model or Settings.load().model
    try:
        raise SystemExit(args.func(args))
    except Fault as fault:
        # One sentence, no stack. Anything that is not a Fault goes up
        # with its traceback intact, because a programming error that
        # reads as a polite message is a bug nobody can locate.
        print(f"\n{fault}", file=sys.stderr)
        raise SystemExit(2) from None
