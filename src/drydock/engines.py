"""Where the model comes from.

Two ways to run the same crew, and the difference is whose account pays.

The API engine talks to the Anthropic API with a key, which bills per token and
gives precise control: our own tool definitions, strict schemas, a hard budget
that stops a run mid-flight.

The Claude Code engine shells out to the `claude` command already installed and
signed in on the machine, so the work runs on whatever plan that person has.
Control is coarser — the tools are Claude Code's, not ours — and in exchange
nobody has to paste an API key into this application, and nothing it does costs
money per run.

What does not change between them is everything that makes this trustworthy:
the baseline, one commit per item, the verification, and the rollback. Those
are ours either way, which is the point. The engine writes code; the harness
decides whether the code is allowed to stay.
"""

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import boundary, netjail
from .netjail import TOOLCHAIN
from .route import LOOK, WEB


class EngineUnavailable(RuntimeError):
    pass


class MalformedAnswer(RuntimeError):
    """The worker answered, and what it wrote is not the shape asked for.

    Kept apart from EngineUnavailable because the two call for opposite
    responses. A worker that never answered has told you nothing and the
    machine may be at fault; one that wrote an answer you cannot read has
    done the work and lost it on the way out, and asking the same question
    again usually gets a readable answer for a fraction of the cost.

    A critic's verdict was lost this way: it rendered the page, read both
    images, judged them and wrote `{"approved": true, "reason": "..."}`
    with an unescaped character two and a half thousand characters in. The
    parse failed, the exception was caught as "could not look at it", no
    gate decision was recorded, and the item shipped without the one
    station that can see having been heard.
    """

    def __init__(self, why: str, text: str = "") -> None:
        super().__init__(why)
        # What it actually wrote, for the report and for one repair.
        self.text = text


def _claude_binary() -> str:
    """The worker command, or a refusal saying why there is not one.

    `DRYDOCK_NO_WORKERS` is the test suite's. Every station used to
    default to the API engine, so a test that built a Session and let it
    run reached a code path that needed a key and failed fast. Making
    the subscription the default made that same path spawn a real
    worker: one run of the suite drew a logo, with a real model, for
    real money, inside a test whose fixture believed it had stubbed
    everything. AGENTS.md says the deterministic tests run without a
    Claude installation, credentials, a network or a paid call, and
    before this there was nothing enforcing it but care.
    """
    if os.environ.get("DRYDOCK_NO_WORKERS"):
        raise EngineUnavailable(
            "DRYDOCK_NO_WORKERS is set, so no worker may be started. A test "
            "reached a real model call: stub the station instead."
        )
    binary = shutil.which("claude")
    if not binary:
        raise EngineUnavailable(
            "the `claude` command is not on PATH. Install Claude Code and sign in."
        )
    return binary


# What a worker writes in its report, declared once.
#
# It used to be declared three times - in the sentence the worker is
# given, in the parse below, and in the dict the orchestrator is handed
# - and twice a field was added to two of the three and vanished.
# `walled` first, which meant a closed network was reported as an
# oversized item; then `evidence`, which meant the ledger could only
# ever hold the entries drydock writes itself. Both were found by
# running the thing and noticing a number was wrong.
#
# So the list is here, the parse and the dict are built from it, and a
# test checks that the sentence names every one.
@dataclass(frozen=True)
class Said:
    """One field of the report, and what to do with what arrives."""

    name: str
    empty: object
    clean: object
    shown: str

    def of(self, payload: dict):
        """The value, cleaned, or the empty one when nothing was said."""
        return self.clean(payload.get(self.name, self.empty))


def _lines(said) -> list[str]:
    """The strings in a list, and nothing else.

    The worker writes this file by hand, so a field declared as a list
    arrives as whatever it wrote: a string, a number, nothing. Anything
    that is not a list of strings becomes an empty list rather than
    reaching the orchestrator as one.
    """
    if not isinstance(said, list):
        return []
    return [line for line in said if isinstance(line, str)]


def _dicts(said) -> list[dict]:
    """The objects in a list, and nothing else. See `_lines`."""
    if not isinstance(said, list):
        return []
    return [line for line in said if isinstance(line, dict)]


WRITTEN = (
    Said("done", False, bool, "true"),
    Said("summary", "", lambda v: str(v or ""), '"..."'),
    Said("files_changed", [], _lines, '["..."]'),
    Said("noticed", [], _lines, '["..."]'),
    Said("question", "", lambda v: str(v or "").strip(), '""'),
    Said("evidence", [], _dicts, "[]"),
)

# Fields this program sets about a worker rather than reading off it.
# Not in the sentence, because the worker does not write them, and in
# the dict for the same reason every other field is.
OURS = ("died", "walled")


def _the_shape() -> str:
    """The JSON the worker is told to write, from the list above."""
    return "{" + ", ".join(f'"{s.name}": {s.shown}' for s in WRITTEN) + "}"


@dataclass
class EngineResult:
    done: bool
    summary: str
    files_changed: list[str]
    noticed: list[str]
    # Something the engineer could not settle on its own. Empty almost
    # always; when it is not, nothing was changed and the item is waiting
    # on an answer rather than on another attempt.
    question: str = ""
    # The worker was taken away rather than finishing. Not the same thing as
    # an item the engineer could not do, and it calls for the opposite
    # response: try the same item again rather than giving up on it.
    died: bool = False
    # The worker could not reach something it needs, so nothing about the
    # item was learned. Set to the cause. Neither another attempt nor a
    # smaller item fixes this, and treating it as either is how a closed
    # network got reported as an oversized task.
    walled: str = ""
    # What the engineer offered as evidence for each requirement. Raw,
    # and never trusted here: `evidence.py` decides what each entry is
    # worth. Carried because the first version of this did not, and a
    # field the worker writes and the parse drops is a field that does
    # not exist - the same way `walled` did not exist for a while.
    evidence: list[dict] = field(default_factory=list)
    dollars: float = 0.0
    turns: int = 0


@dataclass
class Ran:
    """What a worker process did. Not what it achieved.

    Kept apart from the report on purpose. A process that exited 1 with
    every turn used is a fact; "the item was too large" is a conclusion,
    and the two were one field for long enough to throw away a finished
    website. See `lifecycle.py` for that run.
    """

    dollars: float = 0.0
    turns: int = 0
    # "" | "clock" | "silence" - which of this program's two clocks
    # reached it, if either did.
    overran: str = ""
    # The Claude Code session, so the next attempt can carry on in it
    # instead of starting a worker that has to read the repository again.
    session: str = ""
    code: int | None = None
    stderr: str = ""
    killed: bool = False
    ours: str = ""

    def died_unasked(self) -> bool:
        """Taken away rather than finished, and nobody here asked."""
        return self.overran == "silence" or (self.killed and not self.overran)


@dataclass
class Done:
    """One autonomous session: what it did, and what it said about it.

    `said_done` is three-valued, and that is the whole point of this
    shape. `True` and `False` are the worker's own answer. `None` means
    it did not leave one - a turn cap, a clock, a crash - and `None` is
    not `False`: what was actually done is then read from the
    repository, which is the only place it was ever really written down.
    """

    session: str = ""
    said_done: bool | None = None
    summary: str = ""
    noticed: list[str] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    question: str = ""
    turns: int = 0
    # It used every turn it was given. Worth knowing and not a verdict:
    # a capped session may have finished the work on its last turn.
    capped: bool = False
    overran: str = ""
    died: bool = False
    walled: str = ""
    dollars: float = 0.0
    # What the process did, in a sentence, for the record and the feed.
    why: str = ""


# What may be run when the project does not have a build command yet. A
# greenfield item has to be able to create one, and a repository with no
# toolchain cannot name the tool it is about to install. This is the list of
# things that bring a project into existence - not a shell. Nothing here
# fetches from the network except a package manager doing its job, and
# nothing here deletes.
# Credentials that would take a worker off the subscription. Removed
# from the environment it runs in rather than trusted to be absent.
AUTH_THAT_IS_NOT_OURS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
)

# Which settings files a worker may load: none of them.
#
# "user" used to be kept here on the reasoning that the person's own
# settings are theirs and not a surprise to them. Measured, that was
# wrong on both halves. The same probe, run twice, differing only in
# this flag:
#
#     --setting-sources user   asked whether its instructions mention a
#                              /marketing or /sales agent: MENTIONED
#     --setting-sources ""     NOT-MENTIONED
#
# So `~/.claude/CLAUDE.md` was reaching every worker - in this case a
# page of marketing and sales agent instructions, in a run about a
# hotel website. With it came `model`, `permissions.defaultMode: auto`,
# an enabled third-party plugin and a block of organisation text naming
# an unrelated repository as trusted. None of that is a surprise to the
# person; all of it is a surprise to the run, and a worker whose
# instructions change when the person edits their own settings is not
# reproducible.
#
# What this does not take away is everything drydock states explicitly:
# the model, the tools, the permission mode and the max turns are CLI
# flags, and the confinement hook arrives by `--settings` as inline
# JSON, which is a different flag and still loaded. Measured: with this
# set to "", a worker asked to `cat /etc/hosts` was still refused by
# the hook.
#
# `--bare` and `--safe-mode` also stop the inheritance and also turn
# hooks off, which would take the confinement with them.
SETTING_SOURCES = (
    "--setting-sources",
    "",
    # And no MCP server, from anywhere, unless this program passed one -
    # which it never does. `--setting-sources ""` only excludes project
    # settings, so it stops a repository's `.mcp.json` and nothing else:
    # user and local scope live in `~/.claude.json`, and claude.ai
    # connectors come from the account rather than from a file. None of
    # those are drydock's to inherit.
    #
    # What it costs a worker to inherit one: tool definitions in its
    # context, a server process to start before it can think, and - with
    # the network closed - a server reaching for something the jail
    # denies. The worker's tools are nine entries chosen here, and that
    # should be true on anybody's machine rather than only on one with
    # nothing configured.
    #
    # Not an optimisation. `ENABLE_TOOL_SEARCH` is left alone: with nine
    # tools there is nothing to defer, and the documented threshold is
    # thirty to fifty.
    "--strict-mcp-config",
)

BOOTSTRAP = (
    "npm",
    "npx",
    "pnpm",
    "yarn",
    "node",
    "python",
    "python3",
    "uv",
    "pip",
    "pip3",
    "go",
    "cargo",
    "mvn",
    "gradle",
    "dotnet",
    "mkdir",
    "ls",
    "cat",
)


# The one command that lets a worker see what it just built. Not a shell
# and not a browser: it starts the project the way the project says it
# starts, measures the page, writes two pictures into the tree and prints
# what it found. The path it is given is validated as a path - no scheme,
# no host, no port - so there is nowhere for it to go but this project.
# Named in `route`, where the confinement hook reads it too - that
# module imports nothing, so the hook does not pay for this one.


# Reading the project, and nothing that changes it. The confinement hook
# already allows every one of these and resolves their path arguments;
# the permission layer was refusing them anyway, so a worker asking
# `ls` or `git log` spent a turn being told no by a layer that was not
# the one enforcing anything. Narrowing the gap between what is
# permitted and what is enforced costs no safety: a command here cannot
# write, and the paths it is given are checked by the same hook either
# way.
#
# Not the toolchains. `python -c` is arbitrary code and the command
# filter cannot sandbox it - that is what the seatbelt profile is for,
# and until it is on by default the permission layer should not be the
# thing that hands it over. The build tool is the one exception and it
# is granted explicitly, because running the project is the job.
#
# Not `find` either, though the confinement hook allows it: `find .
# -delete` and `find . -exec` write, and the worker has `Glob` and
# `Grep` for the thing it actually wants. Not `sed`, for `sed -i`.
# Nothing else here can change a byte - a redirection is refused
# outright by the hook, so none of these has anywhere to put output.
LOOKING = (
    "ls",
    "cat",
    "head",
    "tail",
    "wc",
    "file",
    "stat",
    "du",
    "grep",
    "rg",
    "sort",
    "uniq",
    "cut",
    "tr",
    "diff",
    "basename",
    "dirname",
    "realpath",
    "pwd",
    "which",
    "echo",
    "date",
)

# Git, read-only. `git` as a wildcard would carry `push`, `reset --hard`
# and `clean -fd` with it - and the commit and the revert are drydock's,
# not the worker's. A worker that could move the branch could undo the
# one thing that makes a failed item free.
READING_HISTORY = (
    "git status",
    "git log",
    "git diff",
    "git show",
    "git blame",
    "git ls-files",
)

# What a worker gets. The same six it was always meant to have, now
# actually the only six it has.
#
# The task-tracking tools are not here, and that is a decision rather
# than an omission. They were tried: named in `--tools`, they did not
# appear in the pool, because on this model they are opt-in. The
# reference says why, and the reason is a reason not to opt in - "On
# newer models, Claude keeps track of multi-step work without a written
# checklist, and the tools' definitions and reminders take up context."
# Adding a checklist the model does not need, to buy context cost, is
# not an improvement; it is a preference with no measurement behind it.
#
# `Task` is not here either. Subagents already run under the
# confinement hook and inherit permission rules - both measured - but
# nothing in this program can yet see a subagent start, see what it was
# refused, or count what it spent. A subagent's refusals do not even
# reach the parent's `permission_denials`. Delegation that cannot be
# observed cannot be reported on, so it stays off until it can be.
THE_TOOLS = (
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "Bash",
)

# In the pool unless taken out, and each one is a way past a boundary
# this program enforces: `Task` spawns work nothing here can see,
# `WebFetch` and `WebSearch` reach the network without the errand desk,
# `Workflow` starts fleets, and the rest reach other sessions, this
# machine's scheduler, or another checkout. `--tools` already leaves
# them out; this is the second lock, because the two flags are read by
# different parts of the permission engine and a tool absent from both
# is absent twice.
NOT_FOR_A_WORKER = (
    "Task",
    "Workflow",
    "WebFetch",
    "WebSearch",
    "SendMessage",
    "ListAgents",
    "RemoteTrigger",
    "PushNotification",
    "CronCreate",
    "CronDelete",
    "CronList",
    "ScheduleWakeup",
    "Monitor",
    "EnterWorktree",
    "ExitWorktree",
    "TaskOutput",
    "TaskStop",
    "Skill",
    "ToolSearch",
    "DesignSync",
    "NotebookEdit",
    "ReportFindings",
)


def _without(tools: tuple[str, ...]) -> list[str]:
    """`--disallowedTools` for each name, as the flag wants them."""
    out: list[str] = []
    for name in tools:
        out += ["--disallowedTools", name]
    return out


def _shell_rule(
    build_command: str, can_look: bool = False, can_fetch: bool = False
) -> str:
    """Which shell commands the worker may run.

    Once a project has a build command the worker is held to it, which is as
    narrow as this gets. Before then it would be held to nothing, and the
    earlier version of this line simply crashed on the empty string - which
    is how greenfield jobs died the moment they reached the first item.
    """
    tool = build_command.split()[0] if build_command.strip() else ""
    if tool:
        allowed = [f"Bash({tool} *)"]
    else:
        allowed = [f"Bash({name} *)" for name in BOOTSTRAP]
    # Reading the project is not a privilege. Both forms of each: a bare
    # `pwd` takes no argument, and `ls src` takes one.
    allowed += [f"Bash({name})" for name in LOOKING]
    allowed += [f"Bash({name} *)" for name in LOOKING]
    allowed += [f"Bash({name} *)" for name in READING_HISTORY]
    if can_look:
        # Both forms: it is useful with no argument at all, which is the
        # home page, and with one path.
        allowed += [f"Bash({LOOK})", f"Bash({LOOK} *)"]
    if can_fetch:
        allowed += [f"Bash({WEB})", f"Bash({WEB} *)"]
    return " ".join(allowed)


# A two-line script rather than a console entry point, because drydock is
# as often a checkout as an installation and `drydock-look` has to work the
# same either way. Written outside every repository: it is ours, and a tool
# that appears in somebody's project is a file they have to explain.
# The commands this program lends a worker, and the module behind each.
OUR_TOOLS = ((LOOK, "drydock.look"), (WEB, "drydock.outside"))


def _put_the_tool_somewhere(
    env: dict, named: tuple[str, str] = (LOOK, "drydock.look")
) -> Path:
    """Write one of our commands where a worker can run it, and return its dir."""
    home = Path(os.environ.get("DRYDOCK_HOME") or Path.home() / ".drydock")
    where = home / "bin"
    where.mkdir(parents=True, exist_ok=True)
    name, module = named
    tool = where / name
    # This interpreter, not whatever `python3` resolves to on the worker's
    # path. PYTHONPATH is already set below for the confinement hook, which
    # is what makes the import work from a checkout.
    wanted = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m {module} "$@"\n'
    if not tool.exists() or tool.read_text() != wanted:
        tool.write_text(wanted)
    tool.chmod(0o755)
    return where


def shell_allowance(build_command: str) -> str:
    """What the engineer may run, said in words rather than as a rule.

    Derived from `_shell_rule` rather than written beside it, because the
    two drifting apart is how a worker comes to believe something it was
    allowed to do is forbidden.

    One did. Its first Bash call succeeded, four `node --check` calls were
    refused with "this command requires approval" - `node` is not the
    build tool - and it concluded "Bash isn't permitted here" and finished
    the item without ever running `npm test`, which it was allowed to run
    the whole time. The refusal never says what is allowed, so the worker
    can only learn the fence by walking into it.
    """
    tool = build_command.split()[0] if build_command.strip() else ""
    if tool:
        return (
            f"Through the shell you may run `{tool}` and nothing else - "
            f"`{build_command}` is the command this project is built and "
            f"checked with. Anything else is refused. A refusal is this "
            f"fence and not a sign that the shell is unavailable: if one "
            f"command is turned down, `{tool}` still works."
        )
    return (
        "This project has no build command yet, so through the shell you "
        "may run the tools that bring one into existence - "
        + ", ".join(f"`{name}`" for name in BOOTSTRAP[:8])
        + " and a few more like them - and nothing else. Anything else is "
        "refused. A refusal is that fence and not a sign that the shell is "
        "unavailable."
    )


# Every worker currently running, so they can be stopped.
#
# subprocess.Popen does not tie a child to its parent: killing this
# application leaves the `claude` process alive, still holding the repository
# and still writing files into it. That is how a resumed run found its tree
# dirty seconds after cleaning it - an orphan from the previous run was
# recreating the files behind it. A process nobody can stop is not a worker,
# it is a leak with a shell.
# How often a quiet worker is looked in on, and how long it has to have
# been quiet before that is worth saying. Named rather than written into
# the loop so a test can wind them down instead of sitting through them.
QUIET_EVERY = 30
QUIET_AFTER = 90

# How long a worker may show nothing before it is treated as stopped rather
# than busy. Working looks like a tool call every few seconds, so five
# minutes with nothing to show is not a long turn.
#
# Measured against partial output - fragments of words as the model writes
# them - which is the only signal that separates a worker writing a long
# file from one whose connection has stalled. Two minutes of producing
# nothing at all is the second.
SILENT_LIMIT = 120

# How recently a worker must have shown something for its clock to be
# extended rather than enforced. Shorter than the silence limit on purpose:
# anything quieter than this is already on its way to being stopped.
STILL_GOING = 60

_WORKERS: set[subprocess.Popen] = set()
_WORKERS_LOCK = threading.Lock()

# Every signal this program sends a worker, by pid. A worker that died of a
# signal nobody here sent is a different problem from one this program
# stopped on purpose, and for two days the two were indistinguishable from
# the outside - an item would simply end with "exited 143" and no account of
# who asked. Writing it down is cheap and turns a mystery into a fact.
_SIGNALLED: dict[int, str] = {}


# How long a worker gets to honour a polite stop before it is killed.
# Asking first is right: a worker given a moment closes its own files. But
# asking was all this did, and a worker that does not honour the signal
# simply carried on - two items ran for a hundred and fifty-four minutes
# against a twelve-minute clock, because the clock fired, asked once, and
# then waited for a process that was busy retrying a network call.
GRACE = 10


def _asked_to_stop(process, why: str) -> None:
    """Stop a worker, and remember that it was us who asked.

    Asked, then told. The telling runs on its own thread because the
    thread that notices is often the one reading the worker's output, and
    that read is exactly what will not return.
    """
    pid = getattr(process, "pid", None)
    if pid is not None:
        _SIGNALLED[pid] = why
    try:
        process.terminate()
    except OSError:
        return

    def insist() -> None:
        # Everything here runs on a daemon thread, where an exception is
        # printed to nobody and the worker is never killed. Guarded rather
        # than trusted.
        try:
            if process.poll() is not None:
                return
            process.kill()
        except (OSError, AttributeError):
            pass

    alarm = threading.Timer(GRACE, insist)
    alarm.daemon = True
    alarm.start()


def _roster() -> Path:
    """Where running workers are written down, outside any one process.

    A set in memory is lost when the application restarts, and a worker is
    not: it keeps its turn, keeps writing files, and the next run finds a
    repository with somebody else's hands in it. Two engineers wrote the
    same page at once this way, and one of them said so in its own notes
    while nothing in this program noticed.

    So the roster is on disk. It is a cache of something the operating
    system already knows, which is why nothing here trusts it further than
    a pid and a path.
    """
    home = Path(os.environ.get("DRYDOCK_HOME") or Path.home() / ".drydock")
    where = home / "workers"
    where.mkdir(parents=True, exist_ok=True)
    return where


def _watch(process: subprocess.Popen) -> None:
    with _WORKERS_LOCK:
        _WORKERS.add(process)
    pid = getattr(process, "pid", None)
    try:
        (_roster() / f"{pid}.json").write_text(
            json.dumps({"pid": pid, "repo": getattr(process, "drydock_repo", "")})
        )
    except (OSError, TypeError):
        pass  # the roster is a convenience, never a precondition


def _forget(process: subprocess.Popen) -> None:
    with _WORKERS_LOCK:
        _WORKERS.discard(process)
    try:
        (_roster() / f"{getattr(process, 'pid', None)}.json").unlink(missing_ok=True)
    except OSError:
        pass


def _alive(pid: int) -> bool:
    """Whether this pid is a process that is still doing something.

    A process that has exited but not been reaped still answers signal 0,
    so a stopped worker looked alive forever and was counted as one. The
    state flag is what separates the two.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # somebody else's, but it exists
    try:
        said = subprocess.run(
            ["ps", "-o", "state=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError:
        return True
    state = said.stdout.strip()
    return bool(state) and not state.startswith("Z")


def _belongs_to(where: str, repo: Path) -> bool:
    """Whether a worker working in `where` belongs to a run in `repo`.

    Not just the repository path. A wave works each item in a worktree
    under drydock's own directory, named after the repository, so matching
    only `str(repo)` found the workers of a single-item run and none of a
    parallel one - which is how stopping a run left three engineers
    writing into worktrees it was about to remove.
    """
    if not where:
        return False
    if where == str(repo):
        return True
    home = Path(os.environ.get("DRYDOCK_HOME") or Path.home() / ".drydock")
    return where.startswith(str(home / "worktrees" / f"{repo.name}-"))


def _orphans(repo: Path | None) -> list[int]:
    """Workers written down by a process that is no longer here.

    Anything in the roster that this process does not own is either dead -
    in which case the note is swept - or alive and not being watched by
    anybody, which is the case worth stopping.
    """
    with _WORKERS_LOCK:
        ours = {p.pid for p in _WORKERS}
    found = []
    for note in _roster().glob("*.json"):
        try:
            said = json.loads(note.read_text())
            pid = int(said["pid"])
        except (OSError, ValueError, KeyError):
            note.unlink(missing_ok=True)
            continue
        if not _alive(pid):
            note.unlink(missing_ok=True)
            continue
        if pid in ours:
            continue
        if repo is None or _belongs_to(str(said.get("repo") or ""), repo):
            found.append(pid)
    return found


def stop_workers(repo: Path | None = None) -> int:
    """Stop every running worker, or only those working in one repository.

    Asked first, then told. A worker given a moment to exit closes its own
    files; one that is killed outright can leave a half-written report
    behind, which the engine would then read as a finished answer.
    """
    with _WORKERS_LOCK:
        targets = [
            p
            for p in _WORKERS
            if p.poll() is None
            and (
                repo is None
                or _belongs_to(str(getattr(p, "drydock_repo", "") or ""), repo)
            )
        ]
    for process in targets:
        _asked_to_stop(process, "everything in this repository was stopped")
    for process in targets:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
        _forget(process)

    stopped = len(targets)
    for pid in _orphans(repo):
        for signal_number in (signal.SIGTERM, signal.SIGKILL):
            if not _alive(pid):
                break
            try:
                os.kill(pid, signal_number)
            except OSError:
                break
            time.sleep(0.4)
            # If it happens to be a child of this process, reap it, or it
            # stays on the roster as a process that answers signals and does
            # nothing. Orphans of a previous run are not ours and launchd
            # reaps those.
            try:
                os.waitpid(pid, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass
        if not _alive(pid):
            (_roster() / f"{pid}.json").unlink(missing_ok=True)
            stopped += 1
    return stopped


def _but_not_the_answer(without: str) -> str:
    """Whatever a station refuses, it cannot refuse the file it answers in.

    The answer comes back through `Write(.drydock-out.json)`, appended to
    what is allowed a line above this. A station that also lists `Write`
    among the tools it does not want leaves a worker that can read the
    repository, run commands, and has nowhere to put what it found: it
    talks to itself until the turn limit and exits without an answer.

    Written twice before it was caught twice - once in the start call,
    where it span for three minutes, and once in the answering path, where
    saying hello came back as `EngineUnavailable: the worker stopped
    without writing an answer (exit 1)`. The second time is what made it
    the engine's business rather than each caller's.
    """
    return " ".join(t for t in without.split() if t != "Write")


def _an_errand_for(repo: Path, look_key: str, looks: int):
    """What one token is allowed to ask for: this repository, this budget.

    A closure rather than a message the worker fills in. The routes are
    the only thing that crosses, and they are checked on both sides;
    everything else - which directory, which command starts it, where
    the pictures go - was decided here when the token was issued.
    """

    def doing(routes: list[str]) -> str:
        from .look import Tally, privileged

        return privileged(list(routes) or ["/"], Tally(key=look_key, limit=looks), repo)

    return doing


def _a_fetch_for(repo: Path, fetch_key: str, fetches: int):
    """What one fetch token is allowed to ask for: this project, this budget.

    The same arrangement as looking, and deliberately not a wider one.
    The worker sends one of `drydock-web`'s own named operations and
    nothing else - no host this side chose, no command, no shell - and
    what runs it is `drydock-web`'s own `main`, so the address check,
    the size caps, the licence recording and the tally are the ones that
    were already there rather than a second copy of them out here.
    """

    def doing(args: list[str]) -> str:
        from .outside import privileged

        return privileged(list(args), fetch_key, fetches, repo)

    return doing


# Platforms where a shell command can be confined by the operating
# system. Claude Code's own sandbox is seatbelt here and bubblewrap on
# Linux; on native Windows it documents that commands run unsandboxed,
# and this program will not pretend otherwise.
CAN_BE_CONFINED = ("darwin", "linux")


class CannotConfine(RuntimeError):
    """There is no enforceable boundary here, so no work is started."""


def _our_own_tools() -> list[str]:
    """Where `drydock-look` and `drydock-web` keep their interpreter.

    `~/.drydock/bin` is already open - it is a toolchain cache - but the
    two-line scripts in it exec this program's own Python, which lives
    in a virtual environment under the home directory and was therefore
    denied. Measured: `drydock-web have` came back `Operation not
    permitted` on the interpreter, and the worker spent a turn retrying
    it outside the sandbox.

    Two paths, and no more. The environment this program runs in, and -
    when it is installed from a checkout, which is how it is developed -
    the package directory the scripts import. Not the checkout: `runs/`,
    `.env` and everything else beside the source stay closed, which is
    the half worth closing.

    What this does open to a worker is this program's own prompts, most
    of which it is given anyway. What it does not open is the rest of
    somebody's home directory, which is what the deny is for.
    """
    home = str(Path.home()) + "/"
    package = Path(__file__).resolve().parent
    # And the directory holding it, because that is the one Python
    # lists to find the package at all: with `src/drydock` open and
    # `src` closed, the import answers "No module named 'drydock'",
    # which is the same failure wearing a different sentence.
    ours = [Path(sys.prefix).resolve(), package, package.parent]
    return [str(p) for p in ours if str(p).startswith(home)]


def _sandbox(repo: Path) -> dict:
    """Claude Code's own sandbox, configured for one repository.

    This is the layer the command filter cannot be. `confine.py` reads
    command names and the paths spelt beside them, and `python -c
    "open(...)"` carries its path inside a program - measured, six
    spellings read a file outside the project before anything here
    closed it. A kernel does not care how a path was spelt.

    Why this rather than only Netjail, which this program already has:
    Netjail is seatbelt and therefore macOS alone, and the thing most
    worth confining - somebody's home directory - needs closing on
    Linux too. The two are not the same boundary and both are kept.
    Netjail wraps the whole worker process, so it covers the built-in
    file tools as well; this one wraps shell commands, which is where
    arbitrary code actually runs. Netjail stays opt-in because it also
    closes the network, which needs its proxy; this is on by default
    because it costs a legitimate build nothing - measured on a real
    `uv sync --frozen` in a real project.

    Writes are already confined to the working directory by default, so
    what is added here is the read side: the home directory closed, and
    the repository and the toolchain caches opened back up.
    """
    home = Path.home()
    return {
        "enabled": True,
        "filesystem": {
            "denyRead": [str(home)],
            "allowRead": [
                str(repo.resolve()),
                *(str(home / p) for p in TOOLCHAIN),
                *_our_own_tools(),
            ],
            "allowWrite": [str(repo.resolve())],
        },
    }


def _confinement(
    repo: Path,
    look_key: str = "",
    looks: int = 0,
    fetch_key: str = "",
    fetches: int = 0,
) -> tuple[str, dict]:
    """Settings and environment that keep the worker inside one repository.

    Claude Code has a real filesystem and no reason of its own to stay
    anywhere. Pointed at an empty project it does the sensible thing for an
    assistant and the wrong thing for this: it looks upwards. On one run it
    walked out of an empty folder and surveyed drydock's own source, then
    planned against that - a job about a restaurant website became a job about
    this codebase.

    Permission patterns could not express it: a deny broad enough to cover
    everything outside also covers the repository, and deny wins over allow.
    A PreToolUse hook can, because it sees the actual path.
    """
    # Shown to hold, not merely written down. `boundary` runs the
    # profile a worker runs under and tries to read a file outside the
    # project with it; a settings block that is silently ignored is the
    # failure this program cannot otherwise see. It raises where the
    # boundary is measurably absent, which is the only safe answer:
    # worker code is about to run.
    try:
        boundary.require(repo)
    except boundary.NotProven as exc:
        raise CannotConfine(str(exc)) from None

    if sys.platform not in CAN_BE_CONFINED:
        # Fail safely rather than quietly running unrestricted. A
        # confinement that is not there is worse than none, because the
        # run then reports one it did not have - the same reason
        # `netjail.around` raises instead of handing the command back.
        raise CannotConfine(
            f"there is no operating-system sandbox for {sys.platform}, so "
            "an engineer cannot be confined here. drydock will not run "
            "worker code without one."
        )
    settings = json.dumps(
        {
            # The kernel's boundary, on by default. The hook below is
            # still here and still useful - it refuses a path before a
            # tool call rather than after - but it is not the thing
            # that enforces.
            "sandbox": _sandbox(repo),
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash|Read|Edit|Write|Glob|Grep|NotebookEdit",
                        "hooks": [
                            {
                                "type": "command",
                                "command": f"{sys.executable} -m drydock.confine",
                            }
                        ],
                    }
                ]
            },
        }
    )
    env = dict(os.environ)
    # The subscription, and nothing competing with it. Claude Code takes
    # an API key in the environment as the auth source and drops the
    # claude.ai login - and then, with connectors disabled, exits 1
    # without writing an answer. Every station reported
    # `EngineUnavailable: the worker stopped without writing an answer`
    # and the real sentence was four lines further down in the same
    # message. A key in the operator's shell should not decide how this
    # authenticates, and now it cannot: the API engine is gone, so
    # nothing downstream has a use for the key either.
    for name in AUTH_THAT_IS_NOT_OURS:
        env.pop(name, None)
    env["DRYDOCK_ROOT"] = str(repo.resolve())
    # The hook runs as its own process and has to be able to import drydock
    # even when this is running from a checkout rather than an installation.
    here = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = here + os.pathsep + env.get("PYTHONPATH", "")
    if looks > 0 and look_key:
        # The budget travels in the environment rather than in the prompt,
        # because the prompt is something the worker can argue with. The
        # tally itself is kept under the drydock home, outside what the
        # worker's file tools may touch, and it is keyed by run and item so
        # that items sharing a tree cannot spend each other's looks.
        env["PATH"] = (
            str(_put_the_tool_somewhere(env, OUR_TOOLS[0])) + os.pathsep + env["PATH"]
        )
        env["DRYDOCK_LOOK_KEY"] = look_key
        env["DRYDOCK_LOOK_LIMIT"] = str(looks)
    if fetches > 0 and fetch_key:
        # Same arrangement, its own tally: an item that spent its looks
        # has not spent its fetches, and neither can borrow the other's.
        where = str(_put_the_tool_somewhere(env, OUR_TOOLS[1]))
        if where not in env["PATH"]:
            env["PATH"] = where + os.pathsep + env["PATH"]
        env["DRYDOCK_WEB_KEY"] = fetch_key
        env["DRYDOCK_WEB_LIMIT"] = str(fetches)
    return settings, env


class ClaudeCodeEngine:
    """Drive the Claude Code CLI as the worker.

    It already has file tools, a shell, and an account. What it does not have
    is a reason to stop, so the bounds come from here: the directory it may
    touch, the commands it may run, and the number of turns it may take.
    """

    name = "claude"

    def __init__(
        self,
        model: str = "opus",
        max_turns: int = 60,
        minutes: float = 12.0,
        ceiling: float = 0.0,
    ) -> None:
        self.model = model
        self.max_turns = max_turns
        # A spend cap handed to the worker itself, not a total this
        # process adds up afterwards. It is the one bound that counts a
        # subagent's spend as well as the main loop's, and it refuses to
        # spawn another once it is reached - which is the only thing
        # standing between a delegating worker and an unbounded bill.
        # Zero is no cap, which is what a run with no budget asks for.
        self.ceiling = ceiling
        # A wall clock as well as a turn count. Turns bound how much a worker
        # does; nothing bounded how long it took, so a worker that stopped
        # producing output stalled the run with no end to it. A run that is
        # over its time is a run that has gone wrong, and saying so beats
        # waiting for an answer that is not coming.
        self.seconds = minutes * 60

    def _worker(
        self,
        repo: Path,
        system: str,
        instruction: str,
        build_command: str,
        on_event=None,
        look_key: str = "",
        looks: int = 0,
        fetch_key: str = "",
        fetches: int = 0,
        resume: str = "",
    ) -> "Ran":
        """Start one confined worker, feed it, and drain it.

        Every flag that bounds a worker is here and nowhere else: the
        tool pool, the two permission lists, the settings isolation, the
        kernel sandbox, the netjail wrap, the turn cap and the clock.
        Two callers use it - the legacy engineer and the autonomous
        session - and that is the point. A second copy of this list is a
        second place for a boundary to go missing, which is exactly how
        `--allowedTools` came to be believed for a year.

        It returns what the process did and nothing about whether the
        work was any good. That question belongs to the verifier.
        """
        binary = _claude_binary()
        command = [
            binary,
            # Carrying on in the same session rather than starting a new
            # one. This is what makes a correction a correction: the
            # worker still has the task, the repository it read and the
            # change it made in front of it. Measured: a fresh worker
            # given the same feedback spent its first four turns reading
            # files the previous one had written.
            *(["--resume", resume] if resume else []),
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            # Partial chunks as they are produced. Nothing here is shown to
            # anybody - a half-written sentence is not progress somebody can
            # read - but they are the only way to tell a worker that is
            # writing a long file from one whose connection has stalled.
            # Both look identical otherwise: no tool call, no text block, no
            # result, for minutes.
            "--include-partial-messages",
            "--model",
            self.model,
            "--max-turns",
            str(self.max_turns),
            # Counts what a subagent spends too, and stops one being
            # spawned past the cap. Left off when nothing asked for a
            # budget, because a cap of zero is not "no cap".
            *(["--max-budget-usd", f"{self.ceiling:.2f}"] if self.ceiling > 0 else []),
            # No settings files at all - not the project's, not the
            # person's. Without this Claude Code walks up from the
            # working directory and loads every `CLAUDE.md` it passes,
            # including ones belonging to a repository that merely
            # happens to contain this project, and a nested `.git` does
            # not stop the walk. A job about a restaurant website was
            # being handed drydock's own instructions to its own
            # implementation agent. The reasoning for the value, and
            # what it measurably keeps out, is at SETTING_SOURCES.
            *SETTING_SOURCES,
            "--permission-mode",
            "acceptEdits",
            # Bounded on purpose: it may read, edit and run the project's own
            # build, and nothing else. Without this it has a shell.
            # Which tools exist. `--allowedTools` does not decide this -
            # the reference says "To restrict which tools are available,
            # use `--tools` instead" - and without it a worker this
            # program believed it had given six tools was handed
            # twenty-eight, `Task` among them. Measured with
            # `--max-turns 0`, which prints the pool and makes no model
            # request; the test that asserts the numbers is
            # test_what_the_worker_can_actually_do.py.
            "--tools",
            ",".join(THE_TOOLS),
            # And the second lock on the ones that reach past a boundary
            # this program enforces. Absent from both flags is absent
            # twice, and the two are read by different parts of the
            # permission engine.
            *_without(NOT_FOR_A_WORKER),
            "--allowedTools",
            " ".join(name for name in THE_TOOLS if name != "Bash")
            + " "
            + _shell_rule(
                build_command,
                can_look=looks > 0 and bool(look_key),
                can_fetch=fetches > 0 and bool(fetch_key),
            ),
            "--append-system-prompt",
            system,
        ]
        settings, env = _confinement(
            repo,
            look_key=look_key,
            looks=looks,
            fetch_key=fetch_key,
            fetches=fetches,
        )
        command[1:1] = ["--settings", settings]

        # The engineer's worker, and only it. Off unless DRYDOCK_NETJAIL=1,
        # and it raises rather than handing back an unjailed command: a
        # confinement that quietly is not there is worse than none,
        # because the run then reports one it did not have.
        #
        # Only this method. `structured` is every other station and none
        # of them has a shell at all, so jailing them would buy nothing
        # and give the planner a new way to fail.
        tokens: list[str] = []
        if netjail.wanted():
            command, env = netjail.around(command, env, inside=repo)
            # The looking cannot happen in there - starting the project
            # and then connecting to it is loopback to loopback, which
            # the profile denies, and seatbelt cannot be told to allow
            # one dynamic port that belongs to one process. So it is done
            # out here and asked for over the desk, with a token that
            # names this item's repository and budget and nothing else.
            if looks > 0 and look_key:
                token = netjail.an_errand(
                    _an_errand_for(repo, look_key, looks), verb="LOOK"
                )
                env["DRYDOCK_LOOK_TOKEN"] = token
                tokens.append(token)
            # And the same for fetching, for the same reason: the jail's
            # proxy tunnels package registries, Wikimedia is not one, and
            # putting it on that list would widen the one thing the list
            # is for. Its own token, so a worker holding one authority
            # does not hold the other.
            if fetches > 0 and fetch_key:
                token = netjail.an_errand(
                    _a_fetch_for(repo, fetch_key, fetches), verb="WEB"
                )
                env["DRYDOCK_WEB_TOKEN"] = token
                tokens.append(token)
            if on_event:
                on_event("tool", netjail.said())

        process = subprocess.Popen(
            command,
            cwd=repo,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            # Its own session, so that nothing can take it down by
            # signalling a group. Started as an ordinary child it sits in
            # this application's process group along with every preview
            # server, and anything in there that cleans up after itself by
            # signalling the group - which is what npm does - stops the
            # worker too. A healthy one died twice this way, mid-sentence,
            # with no clock of ours anywhere near it. The preview already
            # ran in its own session; the workers did not.
            start_new_session=True,
        )
        process.drydock_repo = str(repo)
        _watch(process)
        process.stdin.write(instruction)
        process.stdin.close()

        dollars, turns, overran, session = self._read(process, on_event)
        if overran and on_event:
            on_event("engine", _why_it_stopped(overran, self.seconds))
        _forget(process)
        # The tokens die with the item. A worker that kept one would hold
        # authority over a repository after its turn had ended.
        for token in tokens:
            netjail.forget(token)

        return Ran(
            dollars=dollars,
            turns=turns,
            overran=overran,
            session=session,
            code=process.returncode,
            stderr=(process.stderr.read() or "").strip()[-1200:],
            killed=_was_killed(process.returncode),
            ours=_SIGNALLED.pop(process.pid, ""),
        )

    def work(
        self,
        repo: Path,
        system: str,
        prompt: str,
        build_command: str,
        on_event=None,
        look_key: str = "",
        looks: int = 0,
        fetch_key: str = "",
        fetches: int = 0,
    ) -> EngineResult:
        # Before the unlink below, and before anything else. A person
        # without Claude Code installed should get that sentence and an
        # untouched repository, not a deleted file and then the
        # sentence.
        _claude_binary()
        report_file = repo / ".drydock-report.json"
        report_file.unlink(missing_ok=True)

        # The turn budget is stated, because a worker that does not know it
        # has one spends the end of it proving work that something else is
        # about to verify anyway, and is cut off before it can report.
        instruction = (
            f"{prompt}\n\n"
            f"You have {self.max_turns} turns. Use roughly the first two "
            "thirds for the item itself and leave the rest; the suite is run "
            "for you afterwards, so turns spent demonstrating that your change "
            "works are turns taken from making it work.\n\n"
            "The last thing you do is write .drydock-report.json in the "
            "repository root, containing exactly this JSON and nothing else:\n"
            f"{_the_shape()}\n"
            # The ledger. Optional, and worth filling in: a green suite
            # says the suite is green, not that what was asked for was
            # done, and `evidence` is the only place the difference gets
            # written down. Statuses are not yours to write - you say
            # what the evidence is, and this program says what it is
            # worth after trying it.
            "`evidence` is a list, one entry per requirement in the item, "
            'each {"requirement": "<quote the item>", "kind": "...", '
            '"pointer": "..."}. Use kind "test" with a pointer like '
            "`tests/test_x.py::test_y` for anything a test shows - name an "
            "existing test when one already shows it rather than writing a "
            'second. Use kind "limitation" with the pointer saying, in a '
            "sentence, what you could not show and how you read the "
            "requirement instead. Do not write a status: whether a test "
            "passed is decided by running it, not by saying so. A "
            "requirement you cannot express as either is still worth an "
            "entry - an unexpressed requirement is the one that gets "
            "quietly skipped.\n"
            "Set done to false if the item could not be done as written. Put "
            "anything outside the item's scope into noticed rather than fixing "
            "it. An item that was finished and not reported is thrown away.\n\n"
            "If the item cannot be done because it contradicts itself or the "
            "direction, or because it turns on something nobody has decided, "
            "do not guess and do not do half of it. Put the one thing you "
            "need settled into `question`, as a question with the options you "
            "can see, and change nothing. Whoever wrote the item will answer "
            "and you will be asked again. Use this once and only for a "
            "decision that is not yours to make - not for anything you could "
            "find out by reading the repository."
        )

        ran = self._worker(
            repo,
            system,
            instruction,
            build_command,
            on_event,
            look_key=look_key,
            looks=looks,
            fetch_key=fetch_key,
            fetches=fetches,
        )

        if not report_file.exists():
            # A worker that fails has to say why. This used to report only
            # that no report appeared, which is the one fact that was already
            # obvious, while the actual reason - a turn limit, a refused
            # permission, a crash - sat unread in a pipe.
            why = ran.stderr
            if ran.overran == "silence":
                # It was this program that killed it, so the exit code is our
                # own signal and says nothing.
                reason = (
                    f"it showed nothing at all for {SILENT_LIMIT // 60} "
                    f"minutes and was stopped. It got through {ran.turns} turns "
                    "first. This is not an item that was too large; it is a "
                    "worker that stopped working, usually on a connection "
                    "that stalled, and the same item is worth trying again"
                )
            elif ran.overran:
                reason = (
                    f"it ran for {self.seconds / 60:.0f} minutes without "
                    f"finishing and was stopped. It got through {ran.turns} turns"
                )
            else:
                reason = "the worker stopped without writing a report"
                if ran.code:
                    reason += f" and exited {ran.code}"
                ours = ran.ours
                if ran.killed:
                    reason += (
                        f". This program stopped it: {ours}"
                        if ours
                        else ". Nothing in this program asked it to stop, and "
                        "it was in a session of its own where a stray group "
                        "signal cannot reach it - so it gave up on its own. "
                        "That is usually a request that stalled, and it says "
                        "nothing about the item"
                    )
            if not ran.overran and ran.turns >= self.max_turns:
                reason += (
                    f". It used all {self.max_turns} turns it was given, which "
                    "usually means the item is too large to be one item"
                )
            if why:
                reason += f".\n\n{why}"
            # Before anything else is concluded from it. A worker that
            # could not reach the model has not told us the item is too
            # large, and the turn count it stopped at means nothing.
            wall = hit_a_wall(reason)
            if wall:
                reason = (
                    f"{wall}, so this item was not attempted. Nothing about "
                    "the item has been established and nothing was changed. "
                    "This is the machine, not the work: a smaller item would "
                    "fail the same way.\n\n" + reason
                )
            return EngineResult(
                done=False,
                summary=reason,
                files_changed=[],
                noticed=[],
                walled=wall,
                # A worker that stopped showing anything is a worker that
                # stopped working, which is not the item's fault and is
                # worth trying again. A worker that used its whole clock
                # really did use it, and would use it again.
                died=ran.died_unasked(),
                dollars=ran.dollars,
                turns=ran.turns,
            )
        payload = json.loads(report_file.read_text())
        report_file.unlink(missing_ok=True)
        return EngineResult(
            **{s.name: s.of(payload) for s in WRITTEN},
            dollars=ran.dollars,
            turns=ran.turns,
        )

    def autonomous(
        self,
        repo: Path,
        system: str,
        task: str,
        build_command: str,
        on_event=None,
        look_key: str = "",
        looks: int = 0,
        fetch_key: str = "",
        fetches: int = 0,
        resume: str = "",
        feedback: str = "",
    ) -> Done:
        """One agent, the whole task, in one session.

        The difference from `work` is not the flags - they are the same
        flags, from the same place - it is what is asked and what is
        concluded. There is no item, no plan and no question channel,
        because there is nobody on the other end of one; and the report
        is read if it is there rather than required, because requiring
        it made the last act of a finished job the act that could
        destroy it.

        `resume` continues the session this returned last time, with
        `feedback` as the only new instruction. That is a correction
        rather than a restart: the worker still has the task and its own
        change in front of it.
        """
        _claude_binary()  # see `work`: refuse before touching the repository
        report_file = repo / ".drydock-report.json"
        # Before, not after. A report left by the previous attempt would
        # otherwise be read as this one's, which is a correction that
        # reports the success of the thing it was sent to fix.
        report_file.unlink(missing_ok=True)

        instruction = feedback if resume else self._the_whole_task(task)
        ran = self._worker(
            repo,
            system,
            instruction,
            build_command,
            on_event,
            look_key=look_key,
            looks=looks,
            fetch_key=fetch_key,
            fetches=fetches,
            resume=resume,
        )

        payload: dict = {}
        if report_file.exists():
            try:
                payload = json.loads(report_file.read_text())
            except ValueError:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            report_file.unlink(missing_ok=True)

        said = {s.name: s.of(payload) for s in WRITTEN} if payload else {}
        capped = not ran.overran and ran.turns >= self.max_turns
        why = _what_the_process_did(ran, self.max_turns, self.seconds)
        return Done(
            session=ran.session or resume,
            said_done=said.get("done") if payload else None,
            summary=said.get("summary", ""),
            noticed=said.get("noticed", []),
            evidence=said.get("evidence", []),
            question=said.get("question", ""),
            turns=ran.turns,
            capped=capped,
            overran=ran.overran,
            died=ran.died_unasked(),
            walled=hit_a_wall(f"{why}\n{ran.stderr}"),
            dollars=ran.dollars,
            why=why,
        )

    def _the_whole_task(self, task: str) -> str:
        """What one autonomous agent is told.

        Shorter than the engineer's instruction because most of that was
        about an item somebody else wrote: what was in scope, what to do
        about a contradiction in it, who to ask. None of that exists
        here. What is left is the task, the bounds, and what this
        program is going to do with the result.
        """
        return (
            f"{task}\n\n"
            "You own this from here. Nothing has been planned for you and "
            "nothing will be: decide what to change, change it, and check "
            "your own work as you go. There is no planner to ask and no "
            "second worker coming.\n\n"
            "When you stop, this program runs the project's build and its "
            "suite itself, counts the tests against the count from before "
            "you started, and reads your diff for tests that were removed, "
            "skipped or weakened. Those are not gates you pass by saying so "
            "- they run against whatever you leave behind - so turns spent "
            "demonstrating that your change works are turns taken from "
            "making it work.\n\n"
            f"You have {self.max_turns} turns and about "
            f"{self.seconds / 60:.0f} minutes.\n\n"
            "Write .drydock-report.json in the repository root, containing "
            f"exactly this JSON and nothing else:\n{_the_shape()}\n"
            "Write it as soon as the work is done, not as the last thing "
            "you do. It is read when it is there and the run does not "
            "depend on it - what changed is read from the repository "
            "either way - but it is where your account of the work goes, "
            "and the one thing it cannot survive is being the act that "
            "runs out of turns. That happened: a finished site, twenty-"
            "seven passing tests, and the report was the sixtieth turn.\n"
            "`evidence` is a list, one entry per requirement in the task, "
            'each {"requirement": "<quote the task>", "kind": "...", '
            '"pointer": "..."}. Use kind "test" with a pointer like '
            "`tests/test_x.py::test_y` for anything a test shows - name an "
            "existing test when one already shows it rather than writing a "
            'second. Use kind "limitation" with the pointer saying, in a '
            "sentence, what you could not show and how you read the "
            "requirement instead. Do not write a status: whether a test "
            "passed is decided by running it, not by saying so.\n"
            "If something cannot be settled from the repository, take the "
            "most reasonable reading, do the work, and put the decision in "
            "`noticed`. Do not stop to ask: nobody is waiting to answer, "
            "and a run that stops for a question is a run that did "
            "nothing. Anything outside what was asked goes in `noticed` "
            "rather than being fixed."
        )

    def _read(self, process, on_event) -> tuple[float, int, str, str]:
        """Drain the worker's output, and stop it if it runs over its time.

        The timer runs on its own thread because reading a pipe blocks: a
        worker that has gone quiet is exactly the case this has to catch, and
        a quiet pipe gives nothing to check a deadline against.
        """
        # When anything last appeared that a person watching would have
        # seen. Not when a line last arrived: a worker whose connection has
        # stalled still has keepalives coming down the pipe, so by that
        # measure it is talking. Declared here rather than beside the other
        # clocks because the alarm below reads it, and a short clock in a
        # test would otherwise fire before it existed.
        showed_at = [time.monotonic()]

        overran = threading.Event()
        extended = [False]

        def ran_out() -> None:
            if process.poll() is not None:
                return
            # A worker that is still producing when its time runs out has
            # not failed; it has run out of budget. An item was stopped at
            # twelve minutes having got through thirty-nine turns, and
            # every file it had written was thrown away. One extension,
            # once, and only for a worker that is visibly working - a
            # stalled one is caught two minutes in by the silence limit and
            # must not be given more time to be stalled in.
            working = time.monotonic() - showed_at[0] < STILL_GOING
            if working and not extended[0]:
                extended[0] = True
                if on_event:
                    on_event(
                        "engine",
                        f"{self.seconds / 60:.0f} minutes gone and still "
                        f"working - {self.seconds / 120:.0f} more, once",
                    )
                later = threading.Timer(self.seconds / 2, ran_out)
                later.daemon = True
                later.start()
                return
            overran.set()
            _asked_to_stop(
                process, f"it ran out of its {self.seconds / 60:.0f} minutes"
            )

        alarm = threading.Timer(self.seconds, ran_out)
        alarm.daemon = True
        alarm.start()

        # Two clocks, and the difference between them is the difference
        # between a worker that is busy and a worker that is stuck.
        #
        # `working_at` is the last sign the model was producing anything at
        # all, down to a fragment of a word. A worker writing a long file
        # moves it constantly; one whose connection has stalled does not
        # move it at any point, which is the only honest way to tell the two
        # apart - from the outside they are identical, with no tool call, no
        # text and no result for minutes.
        #
        # `showed_at` is the last thing a person watching would have seen,
        # which is what the message below is about. Both were once the same
        # clock, and either choice alone is wrong: watching only the raw
        # pipe kept a stalled worker alive for six minutes, and killing on
        # nothing-shown would stop a worker halfway through writing a
        # stylesheet.
        working_at = [time.monotonic()]
        quiet = threading.Event()
        silent = threading.Event()

        def still_there() -> None:
            while not quiet.wait(QUIET_EVERY):
                stuck = time.monotonic() - working_at[0]
                unseen = time.monotonic() - showed_at[0]
                if stuck >= SILENT_LIMIT and process.poll() is None:
                    silent.set()
                    _asked_to_stop(
                        process, f"it produced nothing for {int(stuck)} seconds"
                    )
                    return
                if unseen >= QUIET_AFTER and on_event:
                    left = self.seconds - (time.monotonic() - began)
                    on_event(
                        "engine",
                        f"still working - {int(unseen // 60)}m "
                        f"{int(unseen % 60):02d}s on one step, "
                        f"{max(0, int(left // 60))}m left on the clock",
                    )

        began = time.monotonic()
        heartbeat = threading.Thread(target=still_there, daemon=True)
        heartbeat.start()

        dollars, turns, counted = 0.0, 0, 0
        # The session this worker is in, so a correction can carry on in
        # it. Announced in the init event and repeated in the result; the
        # last one seen is kept, because a resumed session reports the id
        # it is continuing and that is the one to use next.
        session = ""
        try:
            for line in process.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # A field present but null is not a number. The worker's
                # output is a wire format from another program and the only
                # safe assumption about it is that it is JSON.
                if isinstance(event.get("session_id"), str) and event["session_id"]:
                    session = event["session_id"]
                if isinstance(event.get("total_cost_usd"), int | float):
                    dollars = event["total_cost_usd"]
                # The worker reports its own turn count, but only in the
                # final message - so a worker that was stopped reported nought
                # turns after twelve minutes of visible work, which is both
                # wrong and the opposite of useful. Count them here as well
                # and keep whichever is larger.
                if event.get("type") == "assistant":
                    counted += 1
                said_turns = event.get("num_turns")
                turns = max(
                    turns,
                    said_turns if isinstance(said_turns, int) else 0,
                    counted,
                )
                working_at[0] = time.monotonic()
                # Reported whether or not anybody is listening: with no
                # listener the clock above would never move and a worker
                # would be stopped five minutes in for working quietly.
                if _report(event, on_event or _nobody):
                    showed_at[0] = time.monotonic()
        finally:
            alarm.cancel()
            quiet.set()

        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
        _forget(process)
        # Which clock reached it first is the difference between "this item
        # is too large" and "this worker stopped working", so the caller is
        # told which rather than that one of them did.
        if silent.is_set():
            return dollars, turns, "silence", session
        return dollars, turns, "clock" if overran.is_set() else "", session

    def structured(
        self,
        repo: Path,
        system: str,
        prompt: str,
        shape: str,
        read_only: bool = True,
        on_event=None,
        tools: str | None = None,
        without: str = "",
    ) -> tuple[dict, float, int]:
        """Ask for an answer in a given shape, and get it as a file.

        Claude Code answers in prose, and parsing prose is how an agent
        pipeline starts producing confident nonsense. Having it write a JSON
        file instead means the answer either validates or visibly does not.
        """
        binary = _claude_binary()
        out = repo / ".drydock-out.json"
        out.unlink(missing_ok=True)

        instruction = (
            f"{prompt}\n\nWrite your answer to .drydock-out.json in the repository "
            f"root as exactly this JSON and nothing else:\n{shape}\n"
            "Write no other file and change nothing else.\n"
            # Watched on one run: the worker wrote the file, then ran
            # `node -e "JSON.parse(...)"` on it, then `git status` to
            # check it had left nothing else behind. Careful, and two
            # round trips spent on checks this program already does -
            # the file is parsed here and a malformed one is handed
            # back once to be written again, and a stray file is swept
            # before anything is committed.
            "The file is read and checked by the program that asked for "
            "it, and you are handed it back to redo if it will not "
            "parse, so do not spend a turn validating it yourself or "
            "checking what the tree looks like afterwards."
        )
        # `tools` is the allowance; `without` is the refusal. Both are needed,
        # because naming the allowed tools only pre-approves them - it does
        # not stop the worker reaching for something else. A reviewer given
        # the diff in its prompt went and read the files anyway, then ran the
        # test suite, and was cut off before it could answer.
        tools = (
            tools
            if tools is not None
            else ("Read Glob Grep" + ("" if read_only else " Edit Write"))
        )
        command = [
            binary,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            # Partial chunks as they are produced. Nothing here is shown to
            # anybody - a half-written sentence is not progress somebody can
            # read - but they are the only way to tell a worker that is
            # writing a long file from one whose connection has stalled.
            # Both look identical otherwise: no tool call, no text block, no
            # result, for minutes.
            "--include-partial-messages",
            "--model",
            self.model,
            "--max-turns",
            str(self.max_turns),
            # Only the person's own settings. Without this, Claude Code
            # walks up from the working directory and loads every
            # `CLAUDE.md` it passes, including ones belonging to a
            # repository that merely happens to contain this project -
            # and a nested `.git` does not stop the walk, which was
            # measured rather than assumed. A job about a restaurant
            # website was being handed drydock's own instructions to its
            # own implementation agent.
            #
            # `--bare` and `--safe-mode` also stop it and also turn hooks
            # off, which would take the confinement with them. This is
            # the one that leaves the hook running; that too was measured.
            *SETTING_SOURCES,
            "--permission-mode",
            "acceptEdits",
            "--allowedTools",
            f"{tools} Write(.drydock-out.json)".strip(),
            *(["--disallowedTools", _but_not_the_answer(without)] if without else []),
            "--append-system-prompt",
            system,
        ]
        settings, env = _confinement(repo)
        command[1:1] = ["--settings", settings]

        process = subprocess.Popen(
            command,
            cwd=repo,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            # Its own session, so that nothing can take it down by
            # signalling a group. Started as an ordinary child it sits in
            # this application's process group along with every preview
            # server, and anything in there that cleans up after itself by
            # signalling the group - which is what npm does - stops the
            # worker too. A healthy one died twice this way, mid-sentence,
            # with no clock of ours anywhere near it. The preview already
            # ran in its own session; the workers did not.
            start_new_session=True,
        )
        process.drydock_repo = str(repo)
        _watch(process)
        process.stdin.write(instruction)
        process.stdin.close()

        # Four, not three. `_read` grew a session id when corrections
        # began resuming the worker's session, and this call site was
        # missed: `structured` is every station that is not the
        # engineer - the planner, the reviewer, the critic - and the
        # suite never caught it because all of them are stubbed in
        # tests. The first real run after the migration had its critic
        # die with "too many values to unpack (expected 3)" after it had
        # already written its verdict. A session id means nothing here;
        # nothing resumes one of these.
        dollars, turns, overran, _session = self._read(process, on_event)
        if overran and on_event:
            on_event("engine", _why_it_stopped(overran, self.seconds))
        _forget(process)

        if not out.exists():
            why = (process.stderr.read() or "").strip()[-1200:]
            raise EngineUnavailable(
                "the worker stopped without writing an answer"
                + (f" (exit {process.returncode})" if process.returncode else "")
                + (f".\n\n{why}" if why else ".")
            )
        written = out.read_text()
        out.unlink(missing_ok=True)
        try:
            payload = json.loads(written)
        except ValueError as exc:
            raise MalformedAnswer(
                f"the worker wrote an answer that is not valid JSON: {exc}",
                written,
            ) from exc
        if not isinstance(payload, dict):
            raise MalformedAnswer(
                f"the worker wrote {type(payload).__name__} where an object was asked for",
                written,
            )
        return payload, dollars, turns


def _was_killed(code: int | None) -> bool:
    """Whether a worker was taken away rather than deciding to stop.

    A process killed by a signal reports a negative code here, and one whose
    own runtime caught the signal and exited reports 128 plus the number -
    which is what the worker does. Either way nobody asked it to stop and
    the item it was given has not been tried.
    """
    if code is None:
        return False
    return code < 0 or 128 < code < 160


# What the worker says when the problem is the machine rather than the
# item. Matched against the worker's own failure text only - never
# against tool output, where a test the engineer wrote may legitimately
# print any of these.
#
# Measured, and the reason this list exists: with the network closed and
# the model API not on the allow-list, the engineer returned "Failed to
# authenticate. API Error: 403 api.anthropic.com is not a package
# registry this run may reach". The orchestrator read a worker that
# wrote no report as an item too large, split it in two, and both halves
# failed the same way. Three workers, one cause, and the run reported
# the wrong one.
WALLED = (
    ("failed to authenticate", "the worker could not authenticate"),
    ("is not somewhere this run may reach", "the sandbox refused an address"),
    ("is not a package registry", "the sandbox refused an address"),
    ("tunnel connection failed", "the sandbox proxy refused the connection"),
    ("could not resolve", "a name could not be resolved"),
    ("enotfound", "a name could not be resolved"),
    ("econnrefused", "a connection was refused"),
    ("eperm", "the sandbox refused a connection"),
    ("operation not permitted", "the sandbox refused a connection"),
    ("api error: 401", "the model API refused the credentials"),
    ("api error: 403", "the model API or the sandbox refused the request"),
    ("api error: 429", "the model API is rate limiting this account"),
    ("api error: 5", "the model API returned a server error"),
)


def hit_a_wall(text: str) -> str:
    """Why this is the machine's fault, or "" if it is not.

    One classifier, used by the engine to label a result and by the
    orchestrator to decide not to retry and not to split. Two copies of
    this would drift and the second one would be the one that mattered.
    """
    said = (text or "").lower()
    for mark, because in WALLED:
        if mark in said:
            return because
    return ""


def _what_the_process_did(ran: "Ran", turns: int, seconds: float) -> str:
    """One sentence about the process, with no conclusion in it.

    Deliberately says nothing about the work. "It used all 60 turns"
    used to be followed by "which usually means the item is too large",
    and that sentence sent a finished job to be split into three.
    """
    if ran.overran == "silence":
        return (
            f"it showed nothing for {SILENT_LIMIT // 60} minutes and was "
            f"stopped, after {ran.turns} turns"
        )
    if ran.overran:
        return f"it ran out of its {seconds / 60:.0f} minutes, after {ran.turns} turns"
    said = f"it stopped after {ran.turns} turns"
    if ran.turns >= turns:
        said += f", which is every one of the {turns} it was given"
    if ran.code:
        said += f", exiting {ran.code}"
    if ran.killed and not ran.ours:
        said += ". Nothing in this program asked it to stop"
    elif ran.killed:
        said += f". This program stopped it: {ran.ours}"
    return said


def _why_it_stopped(which: str, seconds: float) -> str:
    if which == "silence":
        return f"stopped - nothing at all for {SILENT_LIMIT // 60} minutes"
    return f"stopped after {seconds / 60:.0f} minutes"


def _nobody(kind: str, text: str) -> None:
    """A listener for when there is none."""


def _report(event: dict, on_event) -> bool:
    """Turn one stream-json line into the same shape the API engine emits.

    Returns whether anything was actually passed on. Most lines are not
    something a person would see: a long turn streams steadily and shows
    nothing, which is the difference between a worker being alive and a
    worker appearing to do anything.
    """
    shown = False
    kind = event.get("type")
    if kind == "assistant":
        for block in event.get("message", {}).get("content", []):
            if block.get("type") == "tool_use":
                detail = ", ".join(
                    f"{k}={str(v)[:50]}"
                    for k, v in list(block.get("input", {}).items())[:2]
                )
                on_event("tool", f"{block.get('name')} {detail}")
                shown = True
            elif block.get("type") == "text" and block.get("text", "").strip():
                on_event("thinking", block["text"].strip())
                shown = True
    elif kind == "result":
        on_event("done", "worker finished")
        shown = True
    return shown
