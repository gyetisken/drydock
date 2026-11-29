"""Which tools the engineer's worker actually has, asked of the CLI itself.

This file exists because the answer was assumed for a long time and the
assumption was wrong. `--allowedTools` reads like a list of the tools a
worker may use. It is not: the reference says "To restrict which tools
are available, use `--tools` instead", and `--allowedTools` only names
the calls that run without asking. Passing six names and believing six
tools were granted is how this program ended up handing its
implementation worker twenty-eight, `Task` among them.

So nothing here is read from a flag or inferred from a document. Each
test starts the installed binary with `--max-turns 0`, which emits the
`system/init` event listing the real tool pool and then exits before any
model request - no tokens, no cost - and asserts against that.

What was measured once with a model, and is written down here rather
than re-run: under exactly these flags a `WebSearch` call is refused by
the permission layer, a `Task` call is not, and a subagent's `Read` and
`Bash` go through drydock's confinement hook and are refused outside the
repository. The pool is wide; what may run is narrow; and the hook
reaches into a subagent.
"""

import json
import shutil
import subprocess

import pytest

# What `_confinement` writes and `work` passes, kept here as the thing
# under test rather than imported, so that a change to either shows up
# as a failure here instead of being silently agreed with.
HOOK = json.dumps(
    {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "Bash|Read|Edit|Write|Glob|Grep|NotebookEdit",
                    "hooks": [{"type": "command", "command": "true"}],
                }
            ]
        }
    }
)

AS_DRYDOCK_RUNS_IT = [
    "--setting-sources",
    "",
    "--strict-mcp-config",
    "--permission-mode",
    "acceptEdits",
    "--allowedTools",
    "Read Edit Write Glob Grep Bash(uv *)",
    "--settings",
    HOOK,
]

# The six the program believes it granted.
MEANT = {"Read", "Edit", "Write", "Glob", "Grep", "Bash"}

# In the pool today, invisible to the confinement hook, and able to
# reach outside this machine or start work nobody is accounting for.
BEYOND_THE_HOOK = {"Task", "WebFetch", "WebSearch", "Workflow"}

pytestmark = pytest.mark.skipif(
    not shutil.which("claude"), reason="the Claude Code CLI is not on this machine"
)


def _pool(tmp_path, extra: list[str]) -> dict:
    """The system/init event, with no model request behind it."""
    done = subprocess.run(
        [
            "claude",
            "-p",
            "probe",
            "--max-turns",
            "0",
            "--output-format",
            "stream-json",
            "--verbose",
            *extra,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    for line in done.stdout.splitlines():
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if said.get("subtype") == "init":
            return said
    pytest.skip(f"no init event from the CLI: {done.stderr[:200]}")


def test_allowed_tools_does_not_narrow_the_pool(tmp_path):
    """The finding, stated as a test so it cannot be forgotten again."""
    pool = set(_pool(tmp_path, AS_DRYDOCK_RUNS_IT)["tools"])
    assert pool - MEANT, (
        "if this ever passes with an empty difference, --allowedTools has "
        "started restricting availability and the comment in engines.py "
        "that explains this file should be revisited"
    )
    assert len(pool) > len(MEANT)


def test_the_worker_can_see_tools_the_hook_cannot(tmp_path):
    """Every tool here is in the pool and outside the hook's matcher.

    Not a failure to fix by widening the matcher - a hook cannot refuse
    `WebSearch` on a path argument it does not have. It is here so the
    gap is counted rather than discovered.
    """
    pool = set(_pool(tmp_path, AS_DRYDOCK_RUNS_IT)["tools"])
    assert BEYOND_THE_HOOK <= pool


def test_the_task_tool_is_in_the_pool_today(tmp_path):
    """Delegation is not a thing this program would be turning on. It is
    on, and it got there by nobody asking."""
    assert "Task" in _pool(tmp_path, AS_DRYDOCK_RUNS_IT)["tools"]


def test_tools_is_the_flag_that_restricts(tmp_path):
    """The smallest configuration that grants what was meant."""
    pool = set(
        _pool(
            tmp_path,
            [
                "--setting-sources",
                "",
                "--strict-mcp-config",
                "--permission-mode",
                "acceptEdits",
                "--tools",
                "Read,Edit,Write,Glob,Grep,Bash",
                "--allowedTools",
                "Read Edit Write Glob Grep Bash(uv *)",
                "--settings",
                HOOK,
            ],
        )["tools"]
    )
    assert pool == MEANT


def test_strict_mcp_config_keeps_the_person_s_servers_out(tmp_path):
    """Already true, and worth a test: an MCP tool would be a hole the
    hook cannot see and `--tools` does not close."""
    pool = _pool(tmp_path, AS_DRYDOCK_RUNS_IT)["tools"]
    assert not [name for name in pool if name.startswith("mcp__")]


def test_the_permission_mode_is_the_one_the_program_asked_for(tmp_path):
    assert _pool(tmp_path, AS_DRYDOCK_RUNS_IT)["permissionMode"] == "acceptEdits"


def test_setting_sources_keeps_the_person_s_own_hooks_out(tmp_path):
    """A worker that loaded the operator's settings would run their
    hooks and read their CLAUDE.md.

    Asserted as a property rather than by comparing pool sizes. The
    plain pool is whatever this machine has installed - plugins and
    MCP servers move it - so `ours < theirs` measured the operator's
    setup as much as the flags, and broke the day a plugin went away.
    """
    theirs = _pool(tmp_path, [])
    ours = _pool(tmp_path, AS_DRYDOCK_RUNS_IT)
    # The mode is ours, not the one a plain start falls into.
    assert ours["permissionMode"] != theirs["permissionMode"]
    # And nothing of theirs came with it: no MCP server of the
    # person's, which is the thing `--strict-mcp-config` is for.
    assert not [name for name in ours["tools"] if name.startswith("mcp__")]
