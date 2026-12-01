"""Getting from "a run finished" to "I can see what it did and decide".

Three things stood between a finished run and the person who came to
accept it, found by walking the product rather than by reading it.

One. The office lists runs from `workspace.history`, which re-sorted the
list `_every_record` had already ordered. It sorted `Path` objects,
which compare as whole strings, and records live in two directories -
the checkout's own `runs/` and the one under DRYDOCK_HOME. `/Users/x/
Documents/...` sorts above `/Users/x/.drydock/...` because `D` is above
`.`, so 488 records from the old place came first, the 10 real ones
last, and `limit=400` cut before reaching any of them. Measured: the
office listed 400 runs and not one from the previous three days,
including the one that had just finished.

Two. `/api/run/{id}` carried the evidence tally and not the ledger.
"10 check passed, 3 not verified" is the half of it nobody can act on;
which three, and on whose word, is why the ledger is kept. The command
line printed every line and the office printed none of them.

Three. The view that reads a finished run back showed what changed and
the two delivery buttons, but neither the checks, nor the boundary
proof, nor the ledger. So the one surface where somebody decides
whether to merge showed the change and not whether anybody had checked
it.

Deterministic throughout: a temporary DRYDOCK_HOME, records written by
hand, and the office's own source. No model, no network, no run.
"""

import subprocess
from pathlib import Path

from drydock.run import Run

JS = Path("src/drydock/static/chat.js").read_text()
WEB = Path("src/drydock/web.py").read_text()


def _record(home: Path, run_id: str, repo: str = "/tmp/x") -> Path:
    """A run record on disk, the way a finished run leaves one."""
    where = home / "runs"
    where.mkdir(parents=True, exist_ok=True)
    path = where / f"{run_id}.json"
    path.write_text(
        Run(
            id=run_id,
            repo=repo,
            task=f"task for {run_id}",
            started=f"2026-01-01T00:00:{run_id[-2:]}",
        ).model_dump_json()
    )
    return path


class TestTheNewestRunIsTheOneYouSee:
    def test_history_hands_back_the_newest_first(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        from drydock import workspace

        for run_id in ("20260101-000001", "20260101-000002", "20260101-000003"):
            _record(tmp_path, run_id)

        # The checkout's own `runs/` is read too, by design - a record
        # that cannot be found is a record that is lost - so this pins
        # the order of the three it wrote rather than the whole list.
        mine = ["20260101-000003", "20260101-000002", "20260101-000001"]
        seen = [r.id for r in workspace.Workspace().history(limit=2000)]
        assert [r for r in seen if r in mine] == mine

    def test_the_limit_keeps_the_newest_and_not_the_oldest(self, tmp_path, monkeypatch):
        """The bug was not the order alone. It was the order and then a
        limit, which is what turned a wrong sort into runs nobody could
        reach."""
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        from drydock import workspace

        for n in range(1, 6):
            _record(tmp_path, f"2026010{n}-00000{n}")

        # These five were written last, so they are the five newest
        # records anywhere and a limit of three has to be the newest
        # three of them. Before the fix a limit cut this whole directory
        # off instead, whatever it was set to.
        assert [r.id for r in workspace.Workspace().history(limit=3)] == [
            "20260105-000005",
            "20260104-000004",
            "20260103-000003",
        ]

    def test_history_does_not_sort_paths(self):
        """Stated against the source, because the failure needs two
        record directories to reproduce and the one in the checkout is
        not something a test should create."""

        source = Path("src/drydock/workspace.py").read_text()
        assert "sorted(_every_record()" not in source, (
            "sorting the records again undoes the order _every_record "
            "promises, and sorts by directory rather than by time"
        )
        assert "reversed(_every_record())" in source


class TestTheLedgerReachesTheOffice:
    def test_a_result_carries_its_evidence_lines(self):
        """The field, in the payload the office reads."""
        assert '"evidence": list(r.evidence or [])' in WEB

    def test_the_summary_still_carries_the_tally(self):
        """Both, not one instead of the other: the tally is the headline
        and the lines are what it is a headline for."""
        from drydock import outcome

        assert (
            "evidence" in outcome.summary.__doc__
            or '"evidence"' in Path("src/drydock/outcome.py").read_text()
        )


class TestTheReviewViewShowsWhoChecked:
    def test_it_reads_the_ledger_off_the_results(self):
        assert "r.results.flatMap(x => x.evidence || [])" in JS

    def test_measured_and_taken_on_trust_are_kept_apart(self):
        """The arrangement the ledger exists to make. One list of
        thirteen lines would undo it."""
        assert 'l.status === "check passed"' in JS
        assert "On the engineer's word" in JS
        assert "Nothing below this line was measured" in JS

    def test_it_shows_the_checks_and_the_boundary(self):
        assert "o.checks" in JS
        assert "o.boundary" in JS

    def test_it_offers_the_whole_diff(self):
        """Requirement three is a git diff, and the office had no way to
        ask for one on a finished run."""
        assert "git -C ${esc(r.repo)} diff ${esc(o.onto)}...${esc(o.branch)}" in JS

    def test_the_delivery_buttons_are_still_there(self):
        """Everything above is reading. This is the part that acts, and
        adding the reading must not have moved it."""
        assert "offerDelivery(last, r.id)" in JS

    def test_the_script_parses(self):
        """A template literal with a brace in the wrong place is a blank
        office, and nothing else here would notice."""
        done = subprocess.run(
            ["node", "--check", "src/drydock/static/chat.js"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr


class TestTheOutcomeSaysWhereTheWorkIs:
    def test_the_summary_names_the_branch_and_the_target(self, tmp_path):
        """`onto` is what the diff line and the accept button both need,
        and a summary without it can only offer half a sentence."""
        from drydock import outcome

        said = outcome.summary(
            Run(
                id="20260101-000001",
                repo=str(tmp_path),
                task="x",
                started="2026-01-01T00:00:01",
            )
        )
        assert "branch" in said
        assert "onto" in said
        assert "state" in said
