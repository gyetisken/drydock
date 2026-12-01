"""First-time setup: everything between installing drydock and using it.

`doctor` answers "can this machine run it". This is the same questions
with a person in front of them - it stops at the first thing that is
missing, says what to do, offers to do the part that can be done from
here, and waits.

What it will do for you: start Claude Code's own login, start `gh auth
login`, and remember which project you picked. What it will not do:
install anything. A command that installs software on somebody's
machine without being asked is a different kind of program, and the
install lines are one copy-paste each.

On credentials it does nothing at all, deliberately. Claude Code has an
OAuth flow of its own and `gh` has a device flow of its own; both are
official, both end with the credential in that program's own store, and
drydock's whole involvement is running the command and asking afterwards
whether it worked. There is no drydock login, no token in the settings
file, and no way for this program to hold one.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import doctor
from .settings import Settings

# Bumped when a step is added that somebody who has already finished
# setup still needs to see. Storing the version rather than a flag is
# what makes that possible without asking for all of it again.
VERSION = "1"


def _ask(question: str, default: bool = True) -> bool:
    """Yes or no. Anything that is not a terminal answers with the default."""
    if not sys.stdin.isatty():
        return default
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        said = input(f"{question} {suffix} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not said:
        return default
    return said in ("y", "yes")


def _run_in_front(command: list[str]) -> int:
    """Hand the terminal over to somebody else's program.

    A login flow prints a code and waits for a browser, so it needs the
    terminal rather than a captured pipe - the reason `doctor` captures
    and this does not.
    """
    print(f"\n  running: {' '.join(command)}\n")
    try:
        return subprocess.run(command, check=False).returncode
    except (OSError, KeyboardInterrupt):
        return 1


def _state(check: doctor.Check) -> str:
    return {doctor.OK: "ok", doctor.WARN: "note", doctor.FAIL: "needs doing"}[
        check.state
    ]


def _say(check: doctor.Check) -> None:
    print(f"  {_state(check):<11} {check.name:<20} {check.said}")


def claude_login() -> bool:
    """Claude Code's own login, run as itself.

    Drydock does not implement an OAuth flow, does not open a browser
    itself, and does not see what comes back. `claude` is started in the
    foreground and does its own thing; afterwards the account record is
    read again to see whether it worked.
    """
    import shutil

    if not shutil.which("claude"):
        print("\n  Claude Code is not installed, so there is nothing to log in to.")
        print("  Install it first:\n")
        print("      npm install -g @anthropic-ai/claude-code\n")
        return False

    print("\n  Claude Code signs in through its own browser login.")
    print("  drydock has no login of its own and never sees the token:")
    print("  the work is billed to whatever subscription `claude` is signed in to.")
    if not _ask("\n  Start it now?"):
        print("\n  Later, run:  claude")
        return False

    _run_in_front(["claude"])
    after = doctor.claude_signed_in()
    _say(after)
    return after.state == doctor.OK


def github_login() -> bool:
    """`gh auth login`, which is GitHub's own device flow.

    Optional. Drydock asks `gh` to act when it pushes a branch or opens
    a pull request, and holds no token itself.
    """
    import shutil

    if not shutil.which("gh"):
        print("\n  The GitHub CLI is not installed. drydock only needs it to push")
        print("  a branch or open a pull request; everything local works without it.\n")
        print("      brew install gh\n")
        return False

    print("\n  GitHub is optional. Without it drydock works locally and cannot push.")
    if not _ask("\n  Log in to GitHub now?", default=False):
        print("\n  Later, run:  gh auth login")
        return False

    _run_in_front(["gh", "auth", "login"])
    after = doctor.github()
    _say(after)
    return after.state == doctor.OK


def pick_project() -> str:
    """Which repository the office opens on. A path and nothing else."""
    if not sys.stdin.isatty():
        return ""
    print("\n  Which project should drydock open on? (blank to skip)")
    try:
        said = input("  path: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""
    if not said:
        return ""
    where = Path(said).expanduser()
    if not where.is_dir():
        print(
            f"  {where} is not a directory. Skipping; you can pick one in the office."
        )
        return ""
    if not (where / ".git").is_dir():
        print(f"  {where} is not a git repository.")
        print("  drydock works on a branch, so it needs one. Skipping.")
        return ""
    print(f"  ok: {where}")
    return str(where)


def walk() -> int:
    """The whole of first-time setup. Returns a process exit code."""
    print("\n  drydock setup\n")
    print("  Four things, and two of them are optional.\n")

    checks = doctor.everything()
    for check in checks:
        _say(check)

    blocked = [c for c in checks if c.state == doctor.FAIL and c.required]

    # Anything that has to be installed is said once, with the line to
    # paste, and setup stops. Installing software for somebody without
    # asking is not this program's business.
    to_install = [c for c in blocked if c.name in ("Python", "git", "Claude Code")]
    if to_install:
        print("\n  Install these first:\n")
        for check in to_install:
            print(f"      {check.fix}")
        print("\n  Then run `drydock setup` again.\n")
        return 1

    if any(c.name == "Claude sign-in" and c.state == doctor.FAIL for c in checks):
        claude_login()

    if any(c.name == "GitHub CLI" and c.state != doctor.OK for c in checks):
        github_login()

    kept = Settings.load()
    chosen = pick_project()
    if chosen:
        kept.last_project = chosen

    # Re-asked rather than assumed: a login that did not take should not
    # be recorded as setup having been finished.
    after = doctor.everything()
    print("\n  where that leaves it\n")
    for check in after:
        _say(check)

    if doctor.ready(after):
        kept.setup_done = VERSION
        kept.save()
        print("\n  Ready. Start with either:\n")
        print('      drydock do --repo <path> "what to change"')
        print("      drydock app\n")
        return 0

    kept.save()
    print("\n  Not ready yet. The lines above marked `needs doing` say what is left.\n")
    return 1


def wanted() -> bool:
    """Whether somebody should be walked through setup before anything else.

    True when it has never been finished on this machine, or when a
    newer drydock added a step. False when it is done, so the second run
    of `drydock app` is not the setup screen again.
    """
    if os.environ.get("DRYDOCK_SKIP_SETUP"):
        return False
    return Settings.load().setup_done != VERSION


def state() -> dict:
    """What the office needs to draw its own version of this.

    The same checks, as data rather than as printed lines, so the two
    front doors cannot disagree about whether this machine is ready.
    """
    checks = doctor.everything()
    return {
        "needed": wanted(),
        "ready": doctor.ready(checks),
        "version": VERSION,
        "last_project": Settings.load().last_project,
        "checks": [
            {
                "name": c.name,
                "state": c.state,
                "said": c.said,
                "fix": c.fix,
                "required": c.required,
            }
            for c in checks
        ],
    }


def finish(project: str = "") -> dict:
    """Record that setup is done. Called by the office when somebody is
    through its version of the walk.

    Only writes. Whether the machine is actually ready is `state`'s
    answer and is asked again here rather than taken on trust, so a
    screen cannot mark itself finished over a missing Claude.
    """
    checks = doctor.everything()
    if not doctor.ready(checks):
        return {"ok": False, "reason": "this machine is not ready yet", **state()}
    kept = Settings.load()
    kept.setup_done = VERSION
    if project:
        where = Path(project).expanduser()
        if where.is_dir():
            kept.last_project = str(where)
    kept.save()
    return {"ok": True, **state()}
