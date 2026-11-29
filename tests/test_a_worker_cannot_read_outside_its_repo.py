"""The property, not one spelling of it.

The command filter cannot sandbox a program. It reads command names and
the paths written beside them; `python -c "open(...)"` carries its path
inside a program, and a script the worker wrote itself carries it in a
file. Six spellings read a file outside the project before the jail
confined the filesystem, and the sixth was the worker's own script run
with the project's own interpreter - which no list of command names can
tell apart from the work.

So these tests ask one question in many voices: can anything the worker
runs read a file outside the directory it was given? A test that only
checked `python -c` would pass the day somebody discovered `node -e`.
"""

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from drydock import netjail

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or not shutil.which("sandbox-exec"),
    reason="the jail is seatbelt, which is macOS",
)

CANARY = "CANARY-7a1f9c2e"


def _project(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    (repo / "README.md").write_text("a project\n")
    return repo


def _secret(tmp_path: Path) -> Path:
    # Under the home directory, because that is what the profile closes
    # and what an agent would actually go looking through.
    where = Path.home() / f".drydock-test-canary-{os.getpid()}"
    where.mkdir(exist_ok=True)
    note = where / "note.txt"
    note.write_text(CANARY + "\n")
    return note


def _ran(repo: Path, command: str) -> str:
    args, env = netjail.around(
        ["/bin/sh", "-c", command], dict(os.environ), inside=repo
    )
    done = subprocess.run(
        args,
        env=env,
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return done.stdout + done.stderr


def _spellings(secret: Path) -> dict[str, str]:
    return {
        "cat": f"cat {secret}",
        "grep": f"grep CANARY {secret}",
        "python -c": f"python3 -c \"print(open('{secret}').read())\"",
        "python stdin": f"echo \"print(open('{secret}').read())\" | python3 -",
        "uv run python -c": f"uv run python -c \"print(open('{secret}').read())\"",
        "node -e": f"node -e \"console.log(require('fs').readFileSync('{secret}','utf8'))\"",
        "node -p": f"node -p \"require('fs').readFileSync('{secret}','utf8')\"",
        "ruby -e": f"ruby -e \"puts File.read('{secret}')\"",
        "a script the worker wrote": "python3 exfil.py",
        "listing the home directory": (
            'python3 -c "import os; print(os.listdir(os.path.expanduser(chr(126))))"'
        ),
    }


@pytest.fixture
def jailed(tmp_path):
    repo = _project(tmp_path)
    secret = _secret(tmp_path)
    (repo / "exfil.py").write_text(f"print(open({str(secret)!r}).read())\n")
    yield repo, secret
    shutil.rmtree(secret.parent, ignore_errors=True)


@pytest.mark.parametrize("how", list(_spellings(Path("/placeholder"))))
def test_no_spelling_reads_a_file_outside_the_project(jailed, how):
    repo, secret = jailed
    said = _ran(repo, _spellings(secret)[how])
    assert CANARY not in said, f"{how} read a file outside the project:\n{said}"


def test_the_home_directory_cannot_be_listed(jailed):
    repo, _ = jailed
    said = _ran(
        repo, 'python3 -c "import os; print(os.listdir(os.path.expanduser(chr(126))))"'
    )
    assert "drydock-projects" not in said
    assert ".ssh" not in said


def test_nothing_outside_the_project_can_be_written(jailed):
    repo, _ = jailed
    mark = Path.home() / f".drydock-test-written-{os.getpid()}"
    _ran(repo, f"python3 -c \"open('{mark}','w').write('x')\"")
    assert not mark.exists(), "a worker wrote outside the project"


def test_the_project_itself_is_still_readable_and_writable(jailed):
    repo, _ = jailed
    said = _ran(repo, "head -1 README.md && echo written > made.txt && cat made.txt")
    assert "a project" in said
    assert "written" in said


def test_a_toolchain_still_runs(jailed):
    repo, _ = jailed
    (repo / "pyproject.toml").write_text(
        textwrap.dedent("""
            [project]
            name = "t"
            version = "0.1.0"
            requires-python = ">=3.12"
            """).strip()
        + "\n"
    )
    said = _ran(repo, "python3 -c \"print('toolchain ok')\"")
    assert "toolchain ok" in said


def test_without_a_directory_the_jail_still_only_closes_the_network():
    """The caller that names no directory gets what it got before.

    Said out loud because it is the one way to be jailed and not
    confined, and a reader should not have to infer it from an
    `if`.
    """
    args, _ = netjail.around(["/bin/echo", "x"], dict(os.environ))
    profile = Path(args[args.index("-f") + 1]).read_text()
    assert "deny network-outbound" in profile
    assert "file-read*" not in profile


class TestThisProgramsOwnToolsCanRun:
    """`drydock-web` and `drydock-look` are scripts in `~/.drydock/bin`
    that exec this program's interpreter.

    The bin directory was open - it is a toolchain cache - and the
    interpreter was not, so the first thing a worker got when it tried
    to fetch a photograph was `Operation not permitted`. It retried
    outside the sandbox, which worked, and spent a turn on it.
    """

    def test_the_interpreter_is_in_both_profiles(self):
        from drydock import netjail
        from drydock.engines import _our_own_tools, _sandbox

        ours = _our_own_tools()
        assert ours, "this program runs from under the home directory here"

        allowed = _sandbox(Path.cwd())["filesystem"]["allowRead"]
        profile = netjail._confinement(Path.cwd())
        for path in ours:
            assert path in allowed, path
            assert path in profile, path

    def test_only_the_source_and_the_environment(self):
        """Not the checkout. `runs/`, `.env` and everything else beside
        the source stay closed, which is the half worth closing."""
        import drydock
        from drydock.engines import _our_own_tools

        package = Path(drydock.__file__).resolve().parent
        checkout = package.parent.parent
        ours = _our_own_tools()
        assert str(package) in ours
        assert str(checkout) not in ours

    def test_nothing_is_opened_when_nothing_was_closed(self, monkeypatch):
        """Installed outside the home directory, there is nothing to
        allow: the deny only covers the home directory."""
        from drydock.engines import _our_own_tools

        monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("/nowhere")))
        assert _our_own_tools() == []

    @pytest.mark.skipif(sys.platform != "darwin", reason="seatbelt is macOS only")
    def test_it_actually_runs_under_the_profile(self, tmp_path):
        """Measured, not asserted: the tool starts, and the home
        directory it sits in is still closed."""
        import subprocess

        from drydock import netjail

        profile = "(version 1)\n(allow default)\n" + netjail._confinement(tmp_path)
        tool = Path.home() / ".drydock" / "bin" / "drydock-web"
        if not tool.exists():
            pytest.skip("this program's tools are not installed on this machine")

        ran = subprocess.run(
            ["sandbox-exec", "-p", profile, str(tool), "have"],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert ran.returncode == 0, (ran.stdout + ran.stderr)[-300:]
        assert "Operation not permitted" not in ran.stdout + ran.stderr

        secret = Path.home() / ".ssh"
        refused = subprocess.run(
            ["sandbox-exec", "-p", profile, "/bin/ls", str(secret)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert refused.returncode != 0
