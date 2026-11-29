"""Reading a test runner's totals.

The count is the whole of the guarantee: a change is allowed to stay only if
the suite still runs at least as many tests as it did before. A runner whose
output cannot be read reports zero, every comparison against zero passes, and
the promise stops being kept without anything appearing to go wrong. Each
sample below is output a real runner produced.
"""

from drydock.parse import read_test_counts

MAVEN = """
[INFO] Tests run: 12, Failures: 0, Errors: 0, Skipped: 1
[INFO] Tests run: 826, Failures: 0, Errors: 0, Skipped: 5
[INFO] BUILD SUCCESS
"""

NODE = """
ℹ tests 14
ℹ suites 3
ℹ pass 13
ℹ fail 1
ℹ cancelled 0
ℹ skipped 0
# tests 14
# suites 3
# pass 13
# fail 1
# cancelled 0
# skipped 0
"""

VITEST = """
 Test Files  3 passed (3)
      Tests  17 passed (17)
   Start at  04:12:33
"""

VITEST_FAILING = """
 Test Files  1 failed | 2 passed (3)
      Tests  2 failed | 15 passed (17)
"""

JEST = """
Test Suites: 1 failed, 4 passed, 5 total
Tests:       3 failed, 1 skipped, 40 passed, 44 total
"""

PYTEST = "=========== 54 passed, 2 skipped in 0.74s ============"

# What a real failing pytest run ends with, uv's warning included. The
# counts come first here and the summary is not the last line, both of
# which the first version of this parser got wrong.
PYTEST_FAILING = """tests/test_till.py .F                                     [100%]
=================================== FAILURES ===================================
____________________ test_the_rounding_happens_once_at_the_end _________________
>       assert total({"a": 1.005, "b": 1.005, "c": 1.005}) == 3.62
E       AssertionError: assert 3.63 == 3.62
=========================== short test summary info ============================
FAILED tests/test_till.py::test_the_rounding_happens_once_at_the_end
1 failed, 1 passed in 0.02s
warning: `VIRTUAL_ENV=/somewhere/.venv` does not match the project environment
"""

# Colour, as a terminal gets it.
PYTEST_COLOURED = (
    "\x1b[31m\x1b[1m2 failed\x1b[0m, \x1b[32m3 passed\x1b[0m\x1b[31m in 0.1s\x1b[0m"
)

# A fixture that raised takes its tests with it.
PYTEST_ERROR = "=========================== 1 error in 0.11s ==================="

GO = """
--- PASS: TestParse (0.00s)
--- FAIL: TestBroken (0.01s)
--- PASS: TestOther (0.00s)
--- SKIP: TestSlow (0.00s)
FAIL
"""

DOTNET = "Failed!  - Failed:     2, Passed:    38, Skipped:     1, Total:    41"


class TestEachRunner:
    def test_maven_takes_the_grand_total_not_the_sum(self):
        assert read_test_counts(MAVEN) == (826, 0, 5)

    def test_node_test(self):
        assert read_test_counts(NODE) == (14, 1, 0)

    def test_vitest_all_passing(self):
        assert read_test_counts(VITEST) == (17, 0, 0)

    def test_vitest_with_failures(self):
        assert read_test_counts(VITEST_FAILING) == (17, 2, 0)

    def test_jest(self):
        assert read_test_counts(JEST) == (44, 3, 1)

    def test_pytest(self):
        assert read_test_counts(PYTEST) == (54, 0, 2)

    def test_pytest_puts_the_failures_first_and_is_still_read(self):
        """The bug this parser had for its whole life.

        pytest writes "1 failed, 1 passed". The shape here expected
        "N passed" with the failures optional and afterwards, so it
        matched the passing half of that line and reported one test and
        nothing wrong - a green baseline for a suite with a real failure
        in it. Measured on a two-test project, not imagined.
        """
        assert read_test_counts(PYTEST_FAILING) == (2, 1, 0)

    def test_the_summary_does_not_have_to_be_the_last_line(self):
        """uv prints a warning after it; a seed plugin prints before."""
        assert read_test_counts(PYTEST_FAILING + "\nnothing to do with tests\n") == (
            2,
            1,
            0,
        )

    def test_colour_does_not_hide_the_numbers(self):
        assert read_test_counts(PYTEST_COLOURED) == (5, 2, 0)

    def test_an_error_is_counted_as_a_failure(self):
        """A fixture that raised did not leave a green suite behind."""
        assert read_test_counts(PYTEST_ERROR) == (1, 1, 0)

    def test_go_counts_its_per_test_lines(self):
        assert read_test_counts(GO) == (4, 1, 1)

    def test_dotnet(self):
        assert read_test_counts(DOTNET) == (41, 2, 1)


class TestWhenItCannotRead:
    def test_unreadable_output_is_zero_rather_than_a_guess(self):
        assert read_test_counts("Everything went fine, probably.") == (0, 0, 0)

    def test_empty_output(self):
        assert read_test_counts("") == (0, 0, 0)

    def test_a_node_run_does_not_get_read_as_pytest(self):
        """node:test prints the word "pass" too, and the pytest shape would
        otherwise half-match it and report the wrong number."""
        assert read_test_counts(NODE)[0] == 14


# node picks its reporter by itself: `tap` when nothing is watching,
# `spec` when it thinks something is. Both say the same numbers in
# different words, and only one of them was ever read - on a CI runner
# that chose the other, a suite that had just passed came back as "0
# tests ran", which the verifier calls a failure.
NODE_SPEC = """\x1b[32m✔ the truck is named on the page\x1b[39m
\x1b[32m✔ every dish is priced\x1b[39m
ℹ tests 2
ℹ suites 0
ℹ pass 2
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 45.3
"""

NODE_SPEC_FAILING = """✔ one
✖ two
ℹ tests 3
ℹ suites 0
ℹ pass 2
ℹ fail 1
ℹ skipped 0
"""


class TestNodesOtherReporter:
    def test_the_spec_reporter_is_counted(self):
        assert read_test_counts(NODE_SPEC) == (2, 0, 0)

    def test_its_failures_are_counted(self):
        assert read_test_counts(NODE_SPEC_FAILING) == (3, 1, 0)

    def test_the_tap_reporter_still_is(self):
        assert read_test_counts(NODE)[0] == 14
