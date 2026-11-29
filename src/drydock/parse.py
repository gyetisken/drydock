"""Pull numbers out of build output.

Every test runner announces its totals in a line with a recognisable shape.
Reading that line is better than asking a model to summarise the log: it is
free, instant, and it cannot round 838 down to "most of them".

The count is the whole of the guarantee this program makes. A runner whose
output cannot be read reports zero, every comparison against zero passes, and
the promise quietly stops being kept - which is exactly what happened to the
first JavaScript project that came through here. So each shape below exists
because a real run produced it.
"""

import re

# Maven surefire: one line per class, then a grand total.
_MAVEN = re.compile(
    r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),\s*Skipped:\s*(\d+)\s*$",
    re.MULTILINE,
)

# Colour, as every one of these runners writes it. Stripped before
# anything is matched: a pattern with `\s+` in it does not survive an
# escape sequence landing between a word and its number.
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")

# pytest's summary line, in whatever order it puts the words.
#
# It leads with the failures when there are any - "1 failed, 1 passed" -
# and the shape here used to be "N passed, optionally N failed". So that
# line read as one passing test and nothing wrong. Measured on a
# two-test project with one real bug in it: the baseline came back
# green, 1 test, 0 failing, and the count the whole guarantee rests on
# was the count of a suite that does not exist.
#
# The line is found first and then every number on it is read, so the
# order stops mattering. The last such line is the summary: uv prints a
# warning after it, and `-p no:randomly` prints a seed before it.
_PYTEST_LINE = re.compile(
    r"^.*?\b\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed)\b.*$",
    re.MULTILINE,
)
_PYTEST_WORD = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)\b")

# node:test's summary block, in either of the two reporters it picks by
# itself. `# tests 2` is the TAP one; `ℹ tests 2` is `spec`, which it
# uses when it thinks something is watching - and which it used on a CI
# runner where the TAP shape had always been assumed. The counts went to
# nought there, which for the verifier is "the suite reported success
# and ran 0 tests" on a suite that had just passed.
_NODE = re.compile(
    r"^\s*[#ℹ]\s*tests (\d+)\s*$.*?"
    r"^\s*[#ℹ]\s*pass (\d+)\s*$.*?"
    r"^\s*[#ℹ]\s*fail (\d+)\s*$",
    re.MULTILINE | re.DOTALL,
)
_NODE_SKIP = re.compile(r"^\s*[#ℹ]\s*skipped (\d+)\s*$", re.MULTILINE)

# Vitest and jest: "Tests  12 passed (12)" / "Tests: 3 failed, 9 passed, 12 total".
_VITEST = re.compile(
    r"^\s*Tests\s+(?:(\d+) failed[^\n]*?\|\s*)?(\d+) passed"
    r"(?:\s*\|\s*(\d+) skipped)?[^\n]*\((\d+)\)",
    re.MULTILINE,
)
_JEST = re.compile(
    r"^Tests:\s+(?:(\d+) failed,\s*)?(?:(\d+) skipped,\s*)?"
    r"(?:(\d+) passed,\s*)?(\d+) total",
    re.MULTILINE,
)

# Go: one ok/FAIL line per package, so this counts PASS lines instead.
_GO = re.compile(r"^(--- (PASS|FAIL|SKIP):)", re.MULTILINE)

# .NET: "Passed! - Failed: 0, Passed: 12, Skipped: 0, Total: 12"
_DOTNET = re.compile(
    r"Failed:\s*(\d+),\s*Passed:\s*(\d+),\s*Skipped:\s*(\d+),\s*Total:\s*(\d+)"
)


def read_test_counts(output: str) -> tuple[int, int, int]:
    # Named read_* rather than test_*: pytest collects anything whose name
    # starts with test_, including a function imported into a test module,
    # and then reports it as an error with a missing fixture.
    """Return (run, failed, skipped). Zeros when nothing can be read."""
    output = _COLOUR.sub("", output or "")
    totals = _MAVEN.findall(output)
    if totals:
        # Surefire prints a line per class and then one grand total. The last
        # match is the total; summing the per-class lines double counts it.
        run, failures, errors, skipped = (int(n) for n in totals[-1])
        return run, failures + errors, skipped

    if match := _DOTNET.search(output):
        failed, _passed, skipped, total = (int(n) for n in match.groups())
        return total, failed, skipped

    # node:test before vitest: its summary also contains the word "pass",
    # which the pytest shape would otherwise half-match.
    if match := _NODE.search(output):
        total, _passed, failed = (int(n) for n in match.groups())
        skipped = int(m.group(1)) if (m := _NODE_SKIP.search(output)) else 0
        return total, failed, skipped

    if match := _VITEST.search(output):
        failed = int(match.group(1) or 0)
        skipped = int(match.group(3) or 0)
        total = int(match.group(4))
        return total, failed, skipped

    if match := _JEST.search(output):
        failed = int(match.group(1) or 0)
        skipped = int(match.group(2) or 0)
        total = int(match.group(4))
        return total, failed, skipped

    if lines := _PYTEST_LINE.findall(output):
        counted: dict[str, int] = {}
        for number, word in _PYTEST_WORD.findall(lines[-1]):
            # "1 error" and "2 errors" are the same word. An error is a
            # test that did not get to run, which is a failure: a
            # fixture that raised takes its tests with it and the suite
            # is not green.
            word = "failed" if word.startswith("error") else word
            counted[word] = counted.get(word, 0) + int(number)
        failed = counted.get("failed", 0)
        skipped = counted.get("skipped", 0)
        # An expected failure ran. It is not a failure and it is not
        # nothing, so it counts towards the total and towards neither of
        # the other two.
        run = (
            failed
            + counted.get("passed", 0)
            + counted.get("xfailed", 0)
            + counted.get("xpassed", 0)
        )
        if run or skipped:
            return run, failed, skipped

    outcomes = _GO.findall(output)
    if outcomes:
        kinds = [kind for _, kind in outcomes]
        return len(kinds), kinds.count("FAIL"), kinds.count("SKIP")

    return 0, 0, 0
