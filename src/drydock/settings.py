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
    # `balanced` is what this program did before there were profiles, and
    # it stays the default: somebody who has not chosen gets what they
    # already had. `fast` is for small, low-risk work somebody is waiting
    # on; `deep` for work where being wrong is expensive. No profile can
    # switch off the inspector, the confinement or the revert.
    profile: str = "balanced"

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
