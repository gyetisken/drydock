"""Proving the filesystem boundary, rather than configuring one.

The sandbox that keeps a worker inside one repository is configured in
the settings JSON handed to Claude Code. That block is the only thing
standing between an agent's shell and somebody's home directory, and
the way it fails is the worst way anything can fail: a key spelt wrong,
or a shape that moved in a release, and the block is ignored. No error,
no warning. The run then reports a confinement it did not have.

Measured, looking for a runtime signal: the `system/init` event Claude
Code emits names its tools, its permission mode, its model, its agents
and its skills. It says nothing about the sandbox. There is no field to
read and no exit code to check, so "is the worker confined" cannot be
asked of the thing being confined.

What can be asked is whether this machine's kernel enforces the rules
drydock would hand it. So that is what this does, before any work
starts: it writes a file in the home directory outside the repository,
runs the same seatbelt profile the worker runs under, and tries to read
it with `/bin/cat`. The read must fail. Then it lists the repository
under the same profile, and that must succeed - a profile that denies
everything is not a boundary, it is a broken build.

Two things this is honest about.

It proves the kernel, not Claude Code's parser. A `sandbox` block that
is silently ignored is still possible; what this removes is the other
half of that risk, which is a machine where the mechanism does not work
at all - `sandbox-exec` gone, seatbelt finally removed, a profile that
stopped meaning what it meant. On macOS, where drydock runs its own
seatbelt jail as well, the proof is of the boundary drydock itself
applies.

And where it cannot prove anything it says so rather than implying it
did. There is no seatbelt on Linux; the boundary there is Claude Code's
bubblewrap, which nothing outside Claude Code can test. That is
reported as `not proven`, in the output and in the record. Set
`DRYDOCK_BOUNDARY=strict` to refuse to run where the boundary cannot be
proven instead.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import netjail

# What the probe file says, so a read that goes through is unmistakable
# in a log rather than looking like an empty file.
SECRET = "if a worker can read this line, the boundary is not there"

STRICT = "DRYDOCK_BOUNDARY"

# One spawn per repository per process. The proof costs two `sandbox-exec`
# calls, which is nothing next to a run, but a worker is started per item
# and per retry and there is no reason to ask the same question twice.
_PROVEN: dict[str, "Proof"] = {}


@dataclass(frozen=True)
class Proof:
    """Whether the boundary holds here, and how that was established."""

    ok: bool
    how: str = ""
    why: str = ""

    def say(self) -> str:
        return self.how if self.ok else self.why


class NotProven(RuntimeError):
    """The boundary could not be shown to hold, and strictness was asked for."""


def _profile(inside: Path) -> str:
    """The rules a worker's own code runs under, as one seatbelt profile.

    `netjail._confinement` is the same text the jail uses, so this
    proves the profile the worker gets rather than one written here to
    pass.
    """
    return "(version 1)\n(allow default)\n" + netjail._confinement(inside)


def _under(profile: str, command: list[str]) -> tuple[int, str]:
    done = subprocess.run(
        ["sandbox-exec", "-p", profile, *command],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return done.returncode, (done.stdout + done.stderr)[-400:]


def _prove_with_seatbelt(repo: Path) -> Proof:
    """Read a file the profile forbids, and one it allows."""
    if not shutil.which("sandbox-exec"):
        return Proof(
            False,
            why=(
                "`sandbox-exec` is not on this machine, so the filesystem "
                "boundary cannot be tested or applied"
            ),
        )
    profile = _profile(repo)
    # In the home directory and outside everything the profile opens up.
    # `.drydock` itself is a toolchain cache and is readable on purpose,
    # so the probe must not live there.
    handle, name = tempfile.mkstemp(prefix=".drydock-boundary-", dir=Path.home())
    probe = Path(name)
    try:
        with os.fdopen(handle, "w") as out:
            out.write(SECRET + "\n")
        code, said = _under(profile, ["/bin/cat", str(probe)])
        if code == 0 or SECRET in said:
            return Proof(
                False,
                why=(
                    f"a file in {Path.home()} outside the project was readable "
                    "under the profile a worker runs with. The boundary is "
                    "configured and not enforced."
                ),
            )
        code, said = _under(profile, ["/bin/ls", "-1", str(repo)])
        if code != 0:
            return Proof(
                False,
                why=(
                    f"the project itself was not readable under the profile: "
                    f"{said.strip()[:200]}. That is a broken profile rather "
                    "than a boundary, and no work can be done under it."
                ),
            )
        return Proof(
            True,
            how=(
                "seatbelt: a file outside the project was refused and the "
                "project was readable, both measured just now"
            ),
        )
    finally:
        probe.unlink(missing_ok=True)


def proof(repo: Path) -> Proof:
    """Whether the boundary holds for this repository, measured once."""
    key = str(repo.resolve())
    if key not in _PROVEN:
        if sys.platform == "darwin":
            _PROVEN[key] = _prove_with_seatbelt(repo)
        else:
            _PROVEN[key] = Proof(
                False,
                why=(
                    f"drydock cannot prove a filesystem boundary on "
                    f"{sys.platform}. The sandbox here is Claude Code's own, "
                    "and nothing outside it can be asked whether it took. "
                    "The settings are still sent; what is missing is the "
                    "evidence that they hold."
                ),
            )
    return _PROVEN[key]


def strict() -> bool:
    """Whether a boundary that cannot be proven should stop the run."""
    return os.environ.get(STRICT, "").strip().lower() == "strict"


def require(repo: Path) -> Proof:
    """The proof, raising where one was demanded and is not there.

    Called where a worker is about to be started. A failure that is
    evidence of no boundary - macOS with a profile that let the probe
    through - stops the run whatever the setting says: that is not an
    unprovable platform, it is a measured hole.
    """
    said = proof(repo)
    if said.ok:
        return said
    if sys.platform == "darwin" or strict():
        raise NotProven(
            f"the boundary around a worker could not be shown to hold: "
            f"{said.why}\n  drydock does not run worker code without one."
        )
    return said


def forget() -> None:
    """Drop what was measured. For tests, and for nothing else."""
    _PROVEN.clear()
