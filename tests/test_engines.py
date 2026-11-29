"""What the worker is allowed to run.

The bound on the worker is the directory it may touch and the commands it may
run. The second one used to be derived by splitting the build command, which
worked for every repository that already had one and crashed on every
repository that did not - which is to say, on every greenfield job, at the
first item, every time.
"""

import pytest

from drydock.engines import (
    BOOTSTRAP,
    LOOKING,
    ClaudeCodeEngine,
    EngineUnavailable,
    _shell_rule,
)


def test_worker_configuration_does_not_require_claude_on_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    engine = ClaudeCodeEngine(model="sonnet", max_turns=7, minutes=1.5)
    assert (engine.model, engine.max_turns, engine.seconds) == ("sonnet", 7, 90)


@pytest.mark.parametrize(
    "method,argument,filename",
    [
        ("work", "npm run build", ".drydock-report.json"),
        # The autonomous session is a second way in and refuses the
        # same way: the report it is about to delete is somebody's file
        # until a worker can actually be started.
        ("autonomous", "npm run build", ".drydock-report.json"),
        ("structured", "{}", ".drydock-out.json"),
    ],
)
def test_launch_requires_claude_before_touching_the_repository(
    tmp_path, monkeypatch, method, argument, filename
):
    # The suite's own lock comes off for this one: what is being checked
    # is the other refusal, the one a person gets when Claude Code is not
    # installed. See tests/conftest.py.
    monkeypatch.delenv("DRYDOCK_NO_WORKERS", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    scratch_file = tmp_path / filename
    scratch_file.write_text("existing file")
    engine = ClaudeCodeEngine()
    with pytest.raises(EngineUnavailable, match="claude.*not on PATH"):
        getattr(engine, method)(tmp_path, "system", "task", argument)
    assert scratch_file.read_text() == "existing file"


def test_the_suite_cannot_start_a_real_worker(tmp_path, monkeypatch):
    """One run of this suite drew a logo with a real model, inside a
    test whose fixture believed it had stubbed every station. Care was
    the only thing stopping it; now there is a lock."""
    import shutil

    monkeypatch.setattr(shutil, "which", lambda _: "/usr/local/bin/claude")
    with pytest.raises(EngineUnavailable, match="DRYDOCK_NO_WORKERS"):
        ClaudeCodeEngine().structured(tmp_path, "system", "task", "{}")


def test_a_project_with_a_build_command_is_held_to_it():
    """One build tool, and reading. The rule used to be the build tool
    alone, and a worker given only that walked into four refusals and
    concluded the shell was shut - see test_the_fence_is_explained."""
    for command, tool in (("mvn -B -q compile", "mvn"), ("npm run build", "npm")):
        rule = _shell_rule(command)
        assert f"Bash({tool} *)" in rule
        others = _named(rule)
        assert others - {tool} <= set(LOOKING) | {"git"}


def test_a_project_with_no_build_command_still_gets_a_rule():
    rule = _shell_rule("")
    assert rule
    assert "Bash(npm *)" in rule
    assert "Bash(uv *)" in rule


def test_whitespace_is_not_a_build_command():
    assert _shell_rule("   ") == _shell_rule("")


def test_the_bootstrap_list_has_nothing_that_deletes_or_fetches():
    for name in BOOTSTRAP:
        assert name not in {"rm", "curl", "wget", "sudo", "ssh", "bash", "sh", "eval"}


def _named(rule: str) -> set[str]:
    """The command names a rule grants, however each one is spelt."""
    import re

    return {m.group(1) for m in re.finditer(r"Bash\(([^\s)]+)", rule)}
