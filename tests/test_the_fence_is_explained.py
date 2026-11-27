"""A worker decided the shell was shut because one command was refused.

The paytest engineer, read out of its own session:

    Bash  find ... -not -path "*/node_modules/*"      -> succeeded
    Bash  node --check a && node --check b            -> requires approval
    Bash  for f in ...; do node --check "$f"; done    -> contains simple_expansion
    Bash  node --check a; node --check b              -> requires approval
    Bash  node --check src/payments.js                -> requires approval
    text  "Bash isn't permitted here, so I'll verify by reading the files
           I changed."

The rule it was given was `Bash(npm *)`. `node` is not `npm`, so those
four were refused correctly. What went wrong is the conclusion: it never
tried `npm test`, which it was allowed to run the whole time, and
delivered the item without running the suite once. The verifier ran it
afterwards and it passed, so nothing broke - but the engineer shipped
work it had never executed.

The refusal does not say what is allowed, so a worker can only learn the
fence by walking into it, and four turns of walking into it reads as a
wall. So it is told, in words, derived from the same build command the
rule is derived from - the two drifting apart is how this class of bug
starts.
"""

import inspect

from drydock import engineer
from drydock.engines import BOOTSTRAP, LOOKING, _shell_rule, shell_allowance


def flat(text: str) -> str:
    return " ".join(text.split())


class TestWhatItSaysWhenThereIsABuildCommand:
    def test_it_names_the_command_that_works(self):
        said = shell_allowance("npm test")
        assert "`npm`" in said
        assert "`npm test`" in said

    def test_it_says_the_rest_are_refused(self):
        assert "Anything else is refused" in shell_allowance("npm test")

    def test_it_says_a_refusal_is_not_a_closed_shell(self):
        """The exact wrong conclusion the engineer drew."""
        said = shell_allowance("npm test")
        assert "not a sign that the shell is unavailable" in said
        assert "if one command is turned down, `npm` still works" in said

    def test_it_follows_the_rule_rather_than_restating_it(self):
        """Derived from the same build command, so the sentence and the
        permission cannot drift apart."""
        for command in ("npm test", "mvn -B test", "cargo test", "go test ./..."):
            tool = command.split()[0]
            assert f"Bash({tool} *)" in _shell_rule(command)
            assert f"`{tool}`" in shell_allowance(command)

    def test_the_source_says_where_it_comes_from(self):
        source = inspect.getsource(shell_allowance)
        assert "_shell_rule" in source


class TestWhatItSaysOnAGreenfieldJob:
    def test_it_describes_the_bootstrap_list_instead(self):
        said = shell_allowance("")
        assert "no build command yet" in said
        for name in ("npm", "node", "python"):
            assert f"`{name}`" in said

    def test_it_still_says_the_rest_are_refused(self):
        said = shell_allowance("")
        assert "Anything else is refused" in said
        assert "not a sign that the shell is unavailable" in said

    def test_the_bootstrap_list_is_the_one_the_rule_uses(self):
        rule = _shell_rule("")
        for name in BOOTSTRAP[:8]:
            assert f"Bash({name} *)" in rule


class TestTheEngineerIsToldAtAll:
    def test_the_prompt_has_a_place_for_it(self):
        assert "{shell}" in engineer.PROMPT

    def test_it_is_built_from_the_build_command(self):
        source = inspect.getsource(engineer.work)
        assert "shell=shell_allowance(build_command)" in source

    def test_it_sits_with_the_build_line(self):
        said = flat(engineer.PROMPT)
        assert said.index("{build_command}") < said.index("{shell}")
        assert said.index("{shell}") < said.index("{task}")


class TestNothingThatWritesWasAllowed:
    """The rule was widened once, deliberately, and this is the line.

    The fence was explained because a worker read four refusals as a
    shut shell and shipped work it never ran. Explaining it was the
    first half; the second is that reading the project is not a
    privilege, and the hook already allowed every one of these and
    resolved their paths. What must not follow is anything that writes
    - `find -delete`, `sed -i`, a second toolchain - because the build
    tool running the project is the one way the worker changes
    anything, and the commit and the revert are drydock's.
    """

    def test_the_build_tool_is_still_granted(self):
        assert "Bash(npm *)" in _shell_rule("npm test")

    def test_looking_was_added_and_nothing_else(self):
        granted = _named(_shell_rule("npm test"))
        assert granted == {"npm", *LOOKING, "git"}

    def test_the_look_tool_is_still_the_only_thing_looking_adds(self):
        before = _named(_shell_rule("npm test"))
        after = _named(_shell_rule("npm test", can_look=True))
        assert after - before == {"drydock-look"}

    def test_nothing_granted_can_change_a_file(self):
        """Named one by one rather than by a rule, because the next
        person to add to `LOOKING` should have to read this list."""
        granted = _named(_shell_rule("npm test", can_look=True, can_fetch=True))
        for writes in (
            "find",
            "sed",
            "awk",
            "rm",
            "mv",
            "cp",
            "tee",
            "touch",
            "mkdir",
            "chmod",
            "ln",
            "truncate",
            "install",
            "dd",
            "python",
            "python3",
            "node",
            "ruby",
            "perl",
            "php",
        ):
            assert writes not in granted, f"{writes} can change a file"

    def test_git_is_read_only(self):
        """`Bash(git *)` would carry push, reset --hard and clean -fd.
        A worker that could move the branch could undo the thing that
        makes a failed item free."""
        rule = _shell_rule("npm test")
        assert "Bash(git *)" not in rule
        for subcommand in ("push", "reset", "clean", "checkout", "commit", "rebase"):
            assert f"git {subcommand}" not in rule

    def test_nothing_new_is_allowed_on_a_greenfield_job(self):
        """The bootstrap list, plus reading. Still no second shell."""
        granted = _named(_shell_rule(""))
        assert set(BOOTSTRAP) <= granted
        assert granted == set(BOOTSTRAP) | set(LOOKING) | {"git"}


def _named(rule: str) -> set[str]:
    """The command names a rule grants, however each one is spelt."""
    import re

    return {m.group(1) for m in re.finditer(r"Bash\(([^\s)]+)", rule)}

    def test_the_allowance_is_prose_and_not_a_rule(self):
        """It must not look like something that grants anything."""
        said = shell_allowance("npm test")
        assert "Bash(" not in said
        assert "--allowedTools" not in said

    def test_the_engineers_other_tools_are_unchanged(self):
        from pathlib import Path

        text = Path("src/drydock/engines.py").read_text()
        assert '"--tools"' in text
