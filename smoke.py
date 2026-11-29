"""The whole product, end to end, on a repository built for the purpose.

    uv run python smoke.py            # work it, accept it
    uv run python smoke.py discard    # work it, throw it away
    uv run python smoke.py office     # the same thing through the office
    uv run python smoke.py --keep     # leave the repository behind to look at

What this covers that `scenario.py` does not: `scenario.py` hands `execute`
a plan somebody wrote and watches one item go through the stations. This
starts where a person starts - one command, a sentence, a repository - and
ends where they end, with the change either on their branch or gone.

    drydock do --repo <repo> "<task>"
    drydock show
    drydock accept --yes     (or discard)

Every step is checked against git rather than against what drydock said:
the branch exists, the commit is on it, the test that was failing passes,
the merge is on `main`, and `main` is untouched until the accept. One real
model call happens here - that is the point of it - so it is not something
to run in a loop.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

# A bug with one right answer and a test that already fails on it, so
# "did it work" is a question git and pytest can answer between them.
BUG = '''"""A till."""


def total(items: dict[str, int], vat: float = 0.2) -> float:
    """The price of a basket, with VAT.

    The VAT is added to each line and the result rounded, which is not
    what the law says: round the total, once, at the end.
    """
    return sum(round(price * (1 + vat), 2) for price in items.values())
'''

TEST = """from till import total


def test_a_single_line():
    assert total({"coffee": 4.00}) == 4.80


def test_the_rounding_happens_once_at_the_end():
    # 1.005 * 1.2 = 1.206 three times. Rounded per line that is 1.21
    # three times, 3.63; rounded once at the end it is 3.62.
    assert total({"a": 1.005, "b": 1.005, "c": 1.005}) == 3.62
"""

TASK = (
    "total() in till.py rounds each line before adding them up, so a "
    "basket of three identical lines comes to a penny more than it should. "
    "Round the total once, at the end. tests/test_till.py already fails on "
    "this."
)


def shell(command: str, cwd: Path, check: bool = True) -> str:
    done = subprocess.run(
        command, cwd=cwd, shell=True, capture_output=True, text=True, check=False
    )
    if check and done.returncode:
        raise SystemExit(
            f"$ {command}\nexited {done.returncode}\n{done.stdout}{done.stderr}"
        )
    return done.stdout + done.stderr


def a_till() -> Path:
    """A repository with a real test command and one failing test."""
    where = Path(tempfile.mkdtemp(prefix="drydock-smoke-")) / "till"
    (where / "tests").mkdir(parents=True)
    (where / "till.py").write_text(BUG)
    (where / "tests" / "test_till.py").write_text(TEST)
    (where / "pyproject.toml").write_text(
        "[project]\nname = 'till'\nversion = '0'\nrequires-python = '>=3.11'\n\n"
        # So `uv run pytest` works in here without anything installed
        # first, which is what drydock's own detection will try.
        "[dependency-groups]\ndev = ['pytest']\n\n"
        "[tool.pytest.ini_options]\npythonpath = ['.']\n"
    )
    shell("git init -q -b main", where)
    shell("git config user.email t@t && git config user.name t", where)
    # .venv and uv.lock arrive the first time anything is run in here;
    # they are not part of what drydock is being asked to change.
    (where / ".gitignore").write_text(".venv/\nuv.lock\n__pycache__/\n")
    shell("git add -A && git commit -q -m 'the till, with the bug in it'", where)
    return where


def _summary(said: str) -> str:
    """pytest's count line, which is not always the last one: uv prints
    a warning after it when the shell has a different venv active."""
    lines = [
        line for line in said.splitlines() if " failed" in line or " passed" in line
    ]
    return lines[-1] if lines else said.strip()[-200:]


def step(number: int, what: str) -> None:
    print(f"\n{'=' * 70}\n{number}. {what}\n{'=' * 70}", flush=True)


def through_the_office(where: Path) -> int:
    """The same job, started and accepted the way the application does.

    Through the office's own endpoints rather than a browser: a
    `TestClient` is the application, with the same session, the same
    gates and the same records. What this adds over the command line is
    the half of the program a browser would be driving - `/api/start`,
    `/api/run`, `/api/delivery`, `/api/accept` - including the part that
    refuses to do anything without `confirm`.
    """
    import time

    from fastapi.testclient import TestClient

    from drydock.web import app, workspace

    client = TestClient(app)
    step(2, "the office: add the project and start the job")
    print(client.post("/api/projects", json={"path": str(where)}).json())
    answer = client.post(
        "/api/start",
        json={
            "project": str(where),
            "command": TASK,
            "engine": "claude",
            "model": "opus",
            "budget": 0.0,
            "profile": "fast",
            "minutes": 0.0,
        },
    ).json()
    print(answer)
    key = answer.get("key")
    if not key:
        raise SystemExit(f"the office would not start it: {answer}")

    began = time.monotonic()
    while time.monotonic() - began < 900:
        if not [
            j for j in client.get("/api/running").json()["jobs"] if j["key"] == key
        ]:
            break
        time.sleep(5)
    session = workspace.sessions.get(key)
    run_id = session.run.id if session and session.run else ""
    if not run_id:
        raise SystemExit("the office started a job with no run behind it")
    print(f"finished in {time.monotonic() - began:.0f}s, run {run_id}")

    step(3, "what the office serves about it")
    said = client.get(f"/api/run/{run_id}").json().get("outcome") or {}
    print(json.dumps({k: said.get(k) for k in ("state", "where", "files")}, indent=1))
    if said.get("state") != "waiting":
        raise SystemExit(f"the work should be waiting, not {said.get('state')!r}")
    if not said.get("files"):
        raise SystemExit("the office says nothing changed")

    step(4, "nothing happens without confirm")
    refused = client.post("/api/accept", json={"run": run_id})
    print(refused.status_code, refused.json())
    if refused.status_code != 400:
        raise SystemExit("the office accepted it without being asked twice")

    step(5, "and with it")
    done = client.post("/api/accept", json={"run": run_id, "confirm": True}).json()
    print(done)
    if not done.get("ok") or done["standing"]["state"] != "accepted":
        raise SystemExit(f"the merge did not happen: {done}")
    said = shell("uv run pytest -q", where, check=False)
    print(_summary(said))
    if "failed" in said:
        raise SystemExit("main does not pass after the office merged it")
    print("\nthe office took it from a sentence to a merge.")
    return 0


def main() -> int:
    if "office" in sys.argv:
        where = a_till()
        print(f"a repository with one failing test: {where}")
        step(1, "the test fails before any of this")
        print(_summary(shell("uv run pytest -q", where, check=False)))
        said = through_the_office(where)
        if "--keep" not in sys.argv:
            shell(f'rm -rf "{where.parent}"', Path.cwd())
        return said

    throwing = "discard" in sys.argv
    keeping = "--keep" in sys.argv
    where = a_till()
    print(f"a repository with one failing test: {where}")

    step(1, "the test fails before any of this")
    said = shell("uv run pytest -q", where, check=False)
    summary = [
        line for line in said.splitlines() if " failed" in line or " passed" in line
    ]
    if not summary or "failed" not in summary[-1]:
        raise SystemExit(f"the test was supposed to fail first:\n{said}")
    print(summary[-1])

    step(2, f'drydock do --repo {where} "..."')
    said = shell(
        f'uv run drydock do --repo "{where}" --profile fast "{TASK}"',
        Path.cwd(),
        check=False,
    )
    print(said[-3000:])
    for wanted in ("run ", "work ", "next"):
        if wanted not in said:
            raise SystemExit(f"the outcome block is missing {wanted!r}")

    # The run, read off disk rather than scraped out of the output.
    home = Path.home() / ".drydock" / "runs"
    record = max(home.glob("*.json"), key=lambda p: p.stat().st_mtime)
    run = json.loads(record.read_text())
    branch = f"drydock/{run['id']}"
    print(f"\nrun {run['id']}  branch {branch}")
    # Resolved on both sides: on macOS a temporary directory is
    # /var/folders/... to the caller and /private/var/folders/... to
    # everything that resolves it, and the two are the same directory.
    if Path(run["repo"]).resolve() != where.resolve():
        raise SystemExit(f"the newest run is not this one: {run['repo']}")

    step(3, "git, not drydock, on where the work is")
    heads = shell("git branch --format='%(refname:short)'", where)
    if branch not in heads.split():
        raise SystemExit(f"{branch} is not here. Branches: {heads.split()}")
    commits = shell(f"git log --oneline main..{branch}", where).strip()
    if not commits:
        raise SystemExit("the branch has nothing on it")
    print(f"{len(commits.splitlines())} commit(s) on the branch:\n{commits}")
    # Untouched until somebody accepts it. The whole promise.
    if shell("git rev-parse main", where) == shell(f"git rev-parse {branch}", where):
        raise SystemExit("main already has the work, before anybody accepted it")
    if "1.005" not in shell(f"git show {branch}:till.py", where):
        print("  note: the fix does not mention the test's own numbers")

    step(4, "the test passes on the branch")
    shell(f"git checkout -q {branch}", where)
    said = shell("uv run pytest -q", where, check=False)
    print(_summary(said))
    if "failed" in said:
        raise SystemExit(f"the branch does not pass its own tests:\n{said}")
    shell("git checkout -q main", where)

    step(5, "drydock show")
    print(shell(f"uv run drydock show --run {run['id']}", Path.cwd()))

    if throwing:
        step(6, "drydock discard --yes")
        print(shell(f"uv run drydock discard --run {run['id']} --yes", Path.cwd()))
        if branch in shell("git branch --format='%(refname:short)'", where).split():
            raise SystemExit("the branch is still here")
        if "round(price" not in (where / "till.py").read_text():
            raise SystemExit("discarding changed the working tree")
        print("the branch is gone and main is exactly as it was")
    else:
        step(6, "drydock accept --yes")
        print(shell(f"uv run drydock accept --run {run['id']} --yes", Path.cwd()))
        said = shell("uv run pytest -q", where, check=False)
        print(_summary(said))
        if "failed" in said:
            raise SystemExit(f"main does not pass after the merge:\n{said}")
        if len(shell("git log -1 --format=%P main", where).split()) != 2:
            raise SystemExit("the merge is not a merge commit")
        print("the fix is on main, and the suite passes there")

    step(7, "drydock show, afterwards")
    said = shell(f"uv run drydock show --run {run['id']}", Path.cwd())
    print(said)
    expected = "discarded" if throwing else "accepted onto main"
    if expected not in said:
        raise SystemExit(f"show does not say {expected!r} afterwards")

    print(f"\n{'=' * 70}\nall of it held." + (f" Kept: {where}" if keeping else ""))
    if not keeping:
        shell(f'rm -rf "{where.parent}"', Path.cwd())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
