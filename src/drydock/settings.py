"""The few choices that are not per-project.

Kept small on purpose. A setting is a decision somebody has to make and then
remember, so each one here has to earn it - and the one that does is the
only thing this program does that leaves the machine.
"""

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def _home() -> Path:
    return Path(os.environ.get("DRYDOCK_HOME") or (Path.home() / ".drydock"))


@dataclass
class Settings:
    # Push the branch and open a draft pull request when a run finishes.
    #
    # Off by default. It was on, for a reason that still holds - a run
    # ending on a local branch nobody can see is a run that ended in the
    # terminal - but "on by default" meant finished work left the machine
    # without anybody asking for it, and a push is the one thing in here
    # that cannot be undone from here: a draft pull request on somebody
    # else's repository has been seen by then, and `git push --delete` is
    # not a retraction.
    #
    # So the default is the local answer. `drydock accept` puts the work
    # on the branch it came from; the office's "Open a pull request"
    # button does this, deliberately, when that is what somebody wants.
    # Turning this on restores the old behaviour exactly.
    publish_when_done: bool = False

    # How much ceremony a job gets unless it says otherwise.
    #
    # `fast` is the default. It was `balanced` while the two profiles
    # meant two architectures and the cautious answer was the one that
    # planned first. They are one architecture now - every profile hands
    # the task to a single agent - so the profile only decides what that
    # agent may spend, and the one somebody is waiting on should not pay
    # for a planning call nobody asked for. `deep` is for work where
    # being wrong is expensive. No profile can switch off the inspector,
    # the confinement or the revert.
    profile: str = "fast"

    # The model a station uses when the command line did not name one.
    #
    # It is here rather than in argparse because `--model` is on four
    # subcommands and was missing a default on three of them: `drydock
    # do` with no flags passed None the whole way down to
    # `subprocess.Popen`, which refuses a None in its argument list and
    # takes the run down with a TypeError before a word of work is done.
    model: str = "opus"

    # Whether somebody has been through first-time setup on this machine.
    #
    # Setup is a walk through what `doctor` checks, so running it twice
    # is harmless - but showing it twice to somebody who has already
    # finished it is the application failing to remember. The version is
    # stored rather than a flag so that a release which adds a step can
    # ask again for that step without asking again for all of them.
    #
    # Nothing secret is kept here, and nothing is kept that drydock
    # could not read again in a second: no token, no account, no
    # repository contents. The Claude and GitHub logins live in those
    # programs' own stores and are asked for fresh every time.
    setup_done: str = ""

    # The project the office opens on, so launching it does not start on
    # an empty screen. A path, nothing more; if it has gone, the office
    # says so rather than failing.
    last_project: str = ""

    @classmethod
    def load(cls) -> "Settings":
        path = _home() / "settings.json"
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self) -> None:
        path = _home() / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))
