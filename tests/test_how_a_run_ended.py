"""The outcome block: one set of answers, three callers.

The block exists because `drydock run`, `drydock show` and the office
each told somebody something different about how a run ended, and none
of them told them the thing that matters - whether the change is on
their branch. So the tests that matter here are about honesty: the
state comes from git rather than from the record, and the next steps
offered are only the ones that can actually be taken.
"""

import subprocess

import pytest

from drydock import deliver, outcome
from drydock.models import Check, Item, ItemResult, Outcome, Plan
from drydock.run import Run


def _git(where, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.fixture
def project(tmp_path):
    where = tmp_path / "project"
    where.mkdir()
    _git(where, "init", "-b", "main")
    _git(where, "config", "user.email", "nobody@example.com")
    _git(where, "config", "user.name", "Nobody")
    (where / "README.md").write_text("a project\n")
    _git(where, "add", ".")
    _git(where, "commit", "-m", "first")
    return where


def _item(id=1, title="make the thing work") -> Item:
    return Item(
        id=id,
        title=title,
        rationale="because it does not",
        files=["src.py"],
        verify_with="tests",
    )


def _run(project, results=None, items=None) -> Run:
    items = items or [_item()]
    run = Run(
        id="20260101-000001",
        repo=str(project),
        task="make the thing work",
        started="2026-01-01T00:00:01",
        anchor=_git(project, "rev-parse", "HEAD"),
    )
    run.plan = Plan(summary="one thing", items=items)
    run.results = results if results is not None else []
    return run


def _done(item=None, files=("src.py",), checks=(), evidence=()) -> ItemResult:
    return ItemResult(
        item=item or _item(),
        outcome=Outcome.DONE,
        files_changed=list(files),
        checks=list(checks),
        evidence=list(evidence),
        note="done",
    )


def _work(project, run: Run) -> None:
    _git(project, "checkout", "-b", run.branch)
    (project / "src.py").write_text("print('hello')\n")
    _git(project, "add", ".")
    _git(project, "commit", "-m", f"work for {run.id}")
    _git(project, "checkout", "main")


class TestWhereTheWorkIs:
    """`deliver.standing`, which is the only part of this that can lie."""

    def test_a_finished_run_says_it_is_not_on_main_yet(self, project):
        run = _run(project, [_done()])
        _work(project, run)

        where = deliver.standing(run)

        assert where.state == deliver.WAITING
        assert "not on main yet" in where.say()

    def test_an_accepted_run_says_it_is_on_main(self, project):
        run = _run(project, [_done()])
        _work(project, run)
        assert deliver.accept(run)[0]

        where = deliver.standing(run)

        assert where.state == deliver.ACCEPTED
        assert "accepted onto main" in where.say()

    def test_an_accepted_run_whose_branch_was_removed_still_says_so(self, project):
        """The merge commit names the run, so this survives the branch."""
        run = _run(project, [_done()])
        _work(project, run)
        assert deliver.accept(run)[0]
        assert deliver.discard(run)[0]

        where = deliver.standing(run)

        assert where.state == deliver.ACCEPTED
        assert "branch has been removed" in where.say()

    def test_a_discarded_run_says_the_branch_is_gone(self, project):
        run = _run(project, [_done()])
        _work(project, run)
        assert deliver.discard(run)[0]

        where = deliver.standing(run)

        assert where.state == deliver.GONE
        assert "discarded" in where.say()

    def test_work_somebody_merged_themselves_is_not_called_waiting(self, project):
        """Read from the repository, not the record.

        Somebody who merged the branch by hand has the change on main,
        and a tool that keeps offering to merge it has stopped looking.
        """
        run = _run(project, [_done()])
        _work(project, run)
        _git(project, "merge", "--no-ff", "--no-edit", run.branch)

        assert deliver.standing(run).state == deliver.ACCEPTED

    def test_somewhere_that_is_not_a_repository_is_an_answer_not_a_crash(
        self, project, tmp_path
    ):
        """This is printed at the end of every run.

        The first version let git's refusal out of here, so a run whose
        project had stopped being a repository finished its work and
        then died printing the summary.
        """
        plain = tmp_path / "not-a-repo"
        plain.mkdir()
        run = _run(project, [_done()])
        run.repo = str(plain)

        where = deliver.standing(run)

        assert where.state == deliver.UNKNOWN
        assert "not a git repository" in where.say()
        assert run.id in outcome.block(run)

    def test_a_project_that_moved_is_not_guessed_at(self, project, tmp_path):
        run = _run(project, [_done()])
        run.repo = str(tmp_path / "gone")

        where = deliver.standing(run)

        assert where.state == deliver.UNKNOWN
        assert "no longer at" in where.say()


class TestWhatIsOffered:
    def test_a_waiting_run_is_offered_both(self, project):
        run = _run(project, [_done()])
        _work(project, run)

        said = [n["command"] for n in outcome.summary(run)["next"]]

        assert any("accept" in c for c in said)
        assert any("discard" in c for c in said)

    def test_an_accepted_run_is_not_offered_accept_again(self, project):
        run = _run(project, [_done()])
        _work(project, run)
        assert deliver.accept(run)[0]

        said = [n["command"] for n in outcome.summary(run)["next"]]

        assert not [c for c in said if "accept" in c]
        assert any("discard" in c for c in said)

    def test_a_discarded_run_is_offered_neither(self, project):
        run = _run(project, [_done()])
        _work(project, run)
        assert deliver.discard(run)[0]

        said = [n["command"] for n in outcome.summary(run)["next"]]

        assert said == [f"drydock show --run {run.id}"]

    def test_reading_the_change_comes_before_accepting_it(self, project):
        """The command line had no answer to "show me what it did".

        It is the step between a run saying it worked and anybody
        agreeing that it did, so it is offered first and it is a git
        command rather than something of ours.
        """
        run = _run(project, [_done()])
        _work(project, run)

        said = [n["command"] for n in outcome.summary(run)["next"]]

        assert said[0].startswith("git -C ")
        assert f"main...{run.branch}" in said[0]
        assert "accept" in said[1]

    def test_nothing_is_offered_to_read_once_the_branch_is_gone(self, project):
        run = _run(project, [_done()])
        _work(project, run)
        assert deliver.discard(run)[0]

        assert not [
            n for n in outcome.summary(run)["next"] if n["command"].startswith("git")
        ]

    def test_every_offer_names_the_run(self, project):
        run = _run(project, [_done()])
        _work(project, run)

        for step in outcome.summary(run)["next"]:
            assert run.id in step["command"]


class TestTheCounts:
    def test_files_are_the_union_in_the_order_they_were_touched(self, project):
        run = _run(
            project,
            [
                _done(files=("a.py", "b.py")),
                _done(item=_item(2), files=("b.py", "c.py")),
            ],
            items=[_item(), _item(2)],
        )

        assert outcome.summary(run)["files"] == ["a.py", "b.py", "c.py"]

    def test_the_last_word_on_each_check_is_the_one_reported(self, project):
        """An item that failed, was retried and passed ended green."""
        run = _run(
            project,
            [
                ItemResult(
                    item=_item(),
                    outcome=Outcome.DONE,
                    checks=[
                        Check(
                            name="tests",
                            command="pytest",
                            passed=False,
                            seconds=1.0,
                        ),
                        Check(name="tests", command="pytest", passed=True, seconds=1.0),
                    ],
                )
            ],
        )

        checks = outcome.summary(run)["checks"]

        assert checks == [{"name": "tests", "passed": True, "detail": ""}]
        assert "FAILED" not in outcome.block(run)

    def test_a_failed_check_is_shouted_rather_than_listed(self, project):
        run = _run(
            project,
            [
                _done(
                    checks=[
                        Check(
                            name="tests", command="pytest", passed=False, seconds=1.0
                        ),
                        Check(
                            name="build", command="uv build", passed=True, seconds=1.0
                        ),
                    ]
                )
            ],
        )

        assert "tests FAILED" in outcome.block(run)
        assert "build passed" in outcome.block(run)

    def test_self_reported_and_checked_do_not_read_the_same(self, project):
        """The distinction the ledger exists for, kept in the summary."""
        checked = _run(
            project,
            [_done(evidence=[{"status": "check passed"}, {"status": "check passed"}])],
        )
        said = _run(
            project,
            [_done(evidence=[{"status": "self-reported"}, {"status": "not verified"}])],
        )

        assert "2 check passed" in outcome.block(checked)
        assert "1 self-reported, 1 not verified" in outcome.block(said)

    def test_a_run_that_claimed_nothing_says_so(self, project):
        assert "nothing was claimed" in outcome.block(_run(project, [_done()]))

    def test_an_item_that_was_not_worked_is_still_counted_in_the_total(self, project):
        run = _run(project, [_done()], items=[_item(), _item(2), _item(3)])

        said = outcome.summary(run)
        assert said["items_done"] == 1
        assert said["items_total"] == 3
        assert "1 done of 3 item(s)" in outcome.block(run)

    def test_the_block_names_the_run_the_branch_and_the_project(self, project):
        run = _run(project, [_done()])
        _work(project, run)

        text = outcome.block(run)

        assert run.id in text
        assert run.branch in text
        assert str(project) in text


class TestTheOfficeIsToldTheSameThing:
    """The office reads `outcome.summary`, so it cannot drift from the CLI.

    And the two endpoints that change a repository refuse to do it
    without `confirm`, which is the office's equivalent of the question
    the command line asks.
    """

    @pytest.fixture
    def saved(self, project, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        monkeypatch.setattr("drydock.run._used_to_be", lambda: tmp_path / "old")
        run = _run(project, [_done()])
        _work(project, run)
        run.save()
        return run

    @pytest.fixture
    def office(self):
        from fastapi.testclient import TestClient

        from drydock.web import app

        return TestClient(app)

    def test_a_run_carries_where_its_work_is(self, saved, office):
        said = office.get(f"/api/run/{saved.id}").json()["outcome"]

        assert said["state"] == deliver.WAITING
        assert said["branch"] == saved.branch
        assert said["onto"] == "main"
        assert said["files"] == ["src.py"]

    def test_both_plans_are_answerable_before_either_happens(self, saved, office):
        said = office.get(f"/api/delivery/{saved.id}").json()

        assert said["ok"]
        assert said["accept"]["ok"] and said["discard"]["ok"]
        assert said["discard"]["destroys"]
        assert said["standing"]["state"] == deliver.WAITING

    @pytest.mark.parametrize("what", ["accept", "discard"])
    def test_nothing_happens_without_confirm(self, saved, office, project, what):
        said = office.post(f"/api/{what}", json={"run": saved.id})

        assert said.status_code == 400
        assert "confirmed" in said.json()["reason"]
        assert deliver.standing(saved).state == deliver.WAITING

    def test_confirming_an_accept_merges_it(self, saved, office, project):
        said = office.post("/api/accept", json={"run": saved.id, "confirm": True})

        assert said.status_code == 200
        assert said.json()["standing"]["state"] == deliver.ACCEPTED
        assert (project / "src.py").exists()

    def test_confirming_a_discard_deletes_the_branch(self, saved, office, project):
        said = office.post("/api/discard", json={"run": saved.id, "confirm": True})

        assert said.status_code == 200
        assert said.json()["standing"]["state"] == deliver.GONE
        assert not (project / "src.py").exists()

    def test_a_run_that_is_not_there(self, office):
        assert office.get("/api/delivery/nope").json() == {
            "ok": False,
            "reason": "no such run",
        }
        assert (
            office.post(
                "/api/accept", json={"run": "nope", "confirm": True}
            ).status_code
            == 404
        )


class TestTheOfficeOffersItTwice:
    """The two buttons, in the page that has to carry them.

    Read out of `chat.js` rather than driven in a browser, which is how
    the rest of this program's interface is tested: the questions here
    are "is it offered", "is it offered where a finished run is read
    back", and "does it ask before it does it" - all answerable from the
    source, and none of them answerable by a screenshot.
    """

    @property
    def chat(self) -> str:
        from pathlib import Path

        import drydock

        return (Path(drydock.__file__).parent / "static" / "chat.js").read_text()

    @property
    def offer(self) -> str:
        """The function itself, and not the one after it."""
        said = self.chat
        start = said.index("async function offerDelivery(")
        return said[start : said.index("async function offerPullRequest(", start)]

    def test_a_finished_job_is_offered_both(self):
        assert "offerDelivery(" in self.chat
        said = self.offer
        assert "/api/delivery/" in said
        assert "data-take" in said and "data-drop" in said

    def test_neither_happens_on_one_press(self):
        """The first press says what would happen; the second does it."""
        said = self.offer
        assert "press again" in said
        assert said.index("const confirm = (") < said.index('send("accept"')

    def test_what_is_sent_is_the_confirmation(self):
        said = self.offer
        assert "confirm: true" in said

    def test_a_run_read_back_is_offered_them_too(self):
        """Two days later is when somebody most wants this."""
        replay = self.chat[self.chat.index("async function replay(") :]
        assert "offerDelivery(last, r.id)" in replay

    def test_a_run_read_back_says_where_its_work_is(self):
        replay = self.chat[self.chat.index("async function replay(") :]
        assert "r.outcome" in replay
        assert "o.where" in replay

    def test_the_pull_request_is_a_different_decision(self):
        """Accepting is local. Publishing pushes a branch to somebody
        else's machine, and the two must not be one button."""
        said = self.offer
        assert "publish" not in said
        assert "/api/publish" in self.chat
