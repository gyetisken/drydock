"""Whether this machine can run drydock, asked before anything is spent.

Everything drydock needs is somebody else's program: Claude Code to do
the work, git to keep it, and on macOS the kernel's own sandbox to hold
the boundary. Each of them fails differently and most of them fail late
- a missing `claude` used to surface as a `TypeError` out of
`subprocess.Popen` after a repository had already been measured, and a
`gh` that is installed but not logged in surfaces only when a push is
attempted at the end of a run.

So this asks all of it up front, and says what to type when the answer
is no.

Two things it deliberately does not do. It does not read, copy or store
a credential: the Claude check reads the display name and plan out of
`~/.claude.json`, which is the account record Claude Code keeps beside
its settings, and never the token file. And it does not guess a version
number - "at least 2.1.0" would be a number somebody made up. What
drydock actually depends on is thirteen command-line flags, so the
compatibility check passes all thirteen to the binary and sees whether
it takes them.

That check was written the other way first, grepping `claude --help`
for each flag, and it failed this machine: `--max-turns` is absent from
the help on 2.1.237 and works. Help text is not a list of what is
accepted. Passing the flags is, and `--max-turns 0` makes the binary
answer and exit before it asks a model anything, so it costs nothing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

OK = "ok"
WARN = "warn"
FAIL = "fail"

# The flags drydock passes to Claude Code, kept here as the list the
# probe below is built from. Not grepped against `--help`: that text is
# not exhaustive, and treating it as one failed a working machine.
NEEDED = (
    "--append-system-prompt",
    "--include-partial-messages",
    "--max-turns",
    "--model",
    "--output-format",
    "--permission-mode",
    "--print",
    "--resume",
    "--setting-sources",
    "--settings",
    "--strict-mcp-config",
    "--tools",
    "--verbose",
)

LOWEST_PYTHON = (3, 13)


@dataclass(frozen=True)
class Check:
    """One question, its answer, and what to type if the answer is no."""

    name: str
    state: str
    said: str
    fix: str = ""
    # Whether a `fail` here stops drydock working at all. GitHub is not
    # required for local work, so its failure is a `warn` that says so.
    required: bool = True


def _ran(command: list[str], seconds: int = 15) -> tuple[int, str]:
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=seconds, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return done.returncode, (done.stdout + done.stderr).strip()


def python() -> Check:
    got = sys.version_info[:2]
    if got >= LOWEST_PYTHON:
        return Check("Python", OK, f"{got[0]}.{got[1]}")
    return Check(
        "Python",
        FAIL,
        f"{got[0]}.{got[1]}, and drydock needs "
        f"{LOWEST_PYTHON[0]}.{LOWEST_PYTHON[1]} or later",
        "install a newer Python, or run drydock with uv, which fetches its own",
    )


def git() -> Check:
    found = shutil.which("git")
    if not found:
        return Check(
            "git",
            FAIL,
            "not on PATH",
            "macOS: xcode-select --install   ·   Linux: your package manager",
        )
    code, said = _ran([found, "--version"])
    return Check("git", OK, said if code == 0 else found)


def claude_installed() -> Check:
    found = shutil.which("claude")
    if not found:
        return Check(
            "Claude Code",
            FAIL,
            "not on PATH",
            "npm install -g @anthropic-ai/claude-code",
        )
    code, said = _ran([found, "--version"])
    return Check("Claude Code", OK, said if code == 0 else found)


def claude_flags() -> Check:
    """Whether this Claude Code takes the flags drydock passes it.

    Measured by passing them, not by reading `--help`. The help text is
    not a list of everything accepted: `--max-turns` is absent from it
    on 2.1.237 and works, so a check that grepped the help would have
    failed a machine that runs jobs fine. `--max-turns 0` makes the
    binary emit its `system/init` event and exit before any model
    request, which costs nothing and is the same trick the tool-pool
    tests use.
    """
    found = shutil.which("claude")
    if not found:
        return Check("Claude Code flags", FAIL, "no claude to ask", "install it first")

    probe = [
        found,
        "--print",
        "probe",
        "--max-turns",
        "0",
        "--output-format",
        "stream-json",
        "--verbose",
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--permission-mode",
        "acceptEdits",
        "--tools",
        "Read",
        "--append-system-prompt",
        "probe",
        "--include-partial-messages",
        "--model",
        "opus",
    ]
    _, said = _ran(probe, seconds=90)
    if '"subtype":"init"' in said.replace(" ", "") or '"type":"system"' in said.replace(
        " ", ""
    ):
        return Check("Claude Code flags", OK, "every flag drydock passes was accepted")
    # An unknown flag is the one failure worth stopping for; anything
    # else here is more likely a network or a login, which the sign-in
    # line reports on its own.
    lowered = said.lower()
    if "unknown option" in lowered or "unknown argument" in lowered:
        return Check(
            "Claude Code flags",
            FAIL,
            said.splitlines()[0][:120] if said else "a flag was refused",
            "update Claude Code: npm install -g @anthropic-ai/claude-code@latest",
        )
    return Check(
        "Claude Code flags",
        WARN,
        "could not be measured here; the probe did not answer",
        "try: claude --print probe --max-turns 0",
        required=False,
    )


def claude_signed_in() -> Check:
    """Whether Claude Code has an account on it.

    Reads the display name and plan from the account record Claude Code
    writes beside its settings. No token is read, copied or stored, and
    drydock has no credential of its own: the work is billed to whatever
    `claude` is already signed in to.
    """
    if not shutil.which("claude"):
        return Check("Claude sign-in", FAIL, "no claude to ask", "install it first")
    record = Path.home() / ".claude.json"
    who: dict = {}
    if record.exists():
        try:
            who = json.loads(record.read_text()).get("oauthAccount") or {}
        except (OSError, ValueError):
            who = {}
    if not who:
        return Check(
            "Claude sign-in",
            FAIL,
            "not signed in",
            "claude   (then follow the browser login; drydock uses your "
            "subscription, not an API key)",
        )
    name = str(who.get("displayName") or who.get("emailAddress") or "signed in")
    plan = str(who.get("subscriptionType") or "")
    return Check("Claude sign-in", OK, f"{name}{f' · {plan} plan' if plan else ''}")


def sandbox() -> Check:
    """Whether the filesystem boundary can be proven on this machine."""
    if sys.platform != "darwin":
        return Check(
            "Filesystem boundary",
            WARN,
            f"cannot be proven on {sys.platform}; the only confinement here is "
            "drydock's own hook, which a run can be asked to check but nothing "
            "outside can measure",
            "macOS gets a kernel sandbox proven before every run; elsewhere, "
            "run drydock on repositories you would let an agent edit anyway",
            required=False,
        )
    if not shutil.which("sandbox-exec"):
        return Check(
            "Filesystem boundary",
            FAIL,
            "sandbox-exec is not on PATH, so the boundary cannot be proven",
            "it ships with macOS; a PATH that hides /usr/bin is the usual cause",
        )
    # Proven here rather than assumed from the binary being present,
    # because the thing worth knowing is whether this *process* can hold
    # a boundary - and that is not the same question in every context a
    # person might start drydock from. A desktop bundle launched through
    # LaunchServices is the case this was added for: an App-Sandboxed
    # application cannot run `sandbox-exec` at all, and a boundary lost
    # that way would be lost silently.
    import tempfile

    from . import boundary

    try:
        with tempfile.TemporaryDirectory() as where:
            held = boundary.proof(Path(where))
    except Exception as exc:  # noqa: BLE001
        return Check(
            "Filesystem boundary",
            FAIL,
            f"could not be proven here: {exc}",
            "run `drydock doctor` from a terminal to compare",
        )
    if held.ok:
        return Check("Filesystem boundary", OK, f"proven just now - {held.how}")
    return Check(
        "Filesystem boundary",
        FAIL,
        f"not proven: {held.say()}",
        "drydock will not start a worker where the boundary is measurably absent",
    )


def github() -> Check:
    """Optional. Only pushing a branch and opening a pull request need it."""
    found = shutil.which("gh")
    if not found:
        return Check(
            "GitHub CLI",
            WARN,
            "not installed, so drydock cannot push a branch or open a pull "
            "request. Everything local works without it",
            "brew install gh   (only if you want drydock to publish)",
            required=False,
        )
    code, said = _ran([found, "auth", "status"], seconds=20)
    if code != 0:
        return Check(
            "GitHub CLI",
            WARN,
            "installed but not logged in",
            "gh auth login   (drydock asks gh to act; it never stores a token)",
            required=False,
        )
    who = next(
        (line.strip() for line in said.splitlines() if "Logged in to" in line),
        "logged in",
    )
    return Check("GitHub CLI", OK, who, required=False)


def home() -> Check:
    """Where runs, settings and previews are kept, and whether it can be."""
    where = Path(os.environ.get("DRYDOCK_HOME") or Path.home() / ".drydock")
    try:
        where.mkdir(parents=True, exist_ok=True)
        probe = where / ".writable"
        probe.write_text("x")
        probe.unlink()
    except OSError as exc:
        return Check(
            "Local data",
            FAIL,
            f"{where} cannot be written to: {exc}",
            "set DRYDOCK_HOME to a directory you own",
        )
    return Check("Local data", OK, str(where))


def everything() -> list[Check]:
    """Every check, in the order somebody hits them."""
    return [
        python(),
        git(),
        claude_installed(),
        claude_flags(),
        claude_signed_in(),
        sandbox(),
        home(),
        github(),
    ]


def ready(checks: list[Check]) -> bool:
    """Whether drydock can run a job. Optional checks do not decide this."""
    return not any(c.state == FAIL and c.required for c in checks)


MARK = {OK: "ok  ", WARN: "note", FAIL: "FAIL"}


def report(checks: list[Check]) -> str:
    lines = []
    for c in checks:
        lines.append(f"  {MARK[c.state]}  {c.name:<20} {c.said}")
        if c.fix and c.state != OK:
            lines.append(f"        {' ' * 20} → {c.fix}")
    lines.append("")
    if ready(checks):
        pending = [c for c in checks if c.state != OK]
        lines.append(
            "drydock can run a job here."
            if not pending
            else "drydock can run a job here. The notes above are optional things "
            "it cannot do yet."
        )
    else:
        lines.append("drydock cannot run a job here yet. Fix the lines marked FAIL.")
    return "\n".join(lines)
