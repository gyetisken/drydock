"""Taking the work, or throwing it away, as two things somebody chose.

Until this existed a run ended with its commits on a branch and no way
to do anything about them except git. The work was safe - nothing has
ever landed on anybody's default branch - but "safe" and "finished" are
different words, and a tool that cannot finish is a tool somebody uses
once.

Both halves are deliberately dull. Accepting is a merge of a branch
this program made onto the branch the person was on, refused unless
their tree is clean. Discarding deletes that branch and nothing else.
Neither pushes, neither opens anything, neither touches a remote.

What each would do is answerable before it is done, by `accepting`
and `discarding`, because the one thing worse than a tool that
cannot finish is one that finishes something else.
"""

from dataclasses import dataclass, field
from pathlib import Path

from .repo import GitError, Repo


@dataclass
class Plan:
    """What an accept or a discard would change, said before it happens."""

    ok: bool
    why: str = ""
    branch: str = ""
    onto: str = ""
    commits: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    # True when this would delete work nobody can get back from a branch.
    destroys: bool = False

    def say(self) -> str:
        if not self.ok:
            return self.why
        lines = [self.why] if self.why else []
        if self.commits:
            lines.append(f"  {len(self.commits)} commit(s):")
            lines += [f"    {c}" for c in self.commits[:10]]
            if len(self.commits) > 10:
                lines.append(f"    ... and {len(self.commits) - 10} more")
        if self.files:
            lines.append(f"  {len(self.files)} file(s):")
            lines += [f"    {f}" for f in self.files[:15]]
            if len(self.files) > 15:
                lines.append(f"    ... and {len(self.files) - 15} more")
        return "\n".join(lines)


# Branches this program made. Never a merge target: a run accepted
# onto another run's branch is work delivered somewhere nobody asked
# for it, which is what happened the first time this was written - a
# clone whose HEAD happened to be a previous run resolved to it.
MINE = "drydock/"


def _checked_out(repo: Repo) -> str:
    """The branch git has checked out right now, if any.

    A different question from `_default_branch`, and conflating the two
    was a bug: `discard` compared the branch it had resolved as the
    target against the branch it was deleting, decided it was not
    standing on it, and git refused the delete because it was.
    """
    code, said = repo._git("symbolic-ref --quiet --short HEAD")
    return said.strip() if code == 0 else ""


def _ordinary_branches(repo: Repo) -> list[str]:
    """Every local branch this program did not make."""
    code, said = repo._git("branch --format=%(refname:short)")
    if code:
        return []
    return [
        line.strip()
        for line in said.splitlines()
        if line.strip() and not line.strip().startswith(MINE)
    ]


def _nearest(repo: Repo, branch: str, among: list[str]) -> str:
    """Whichever of `among` forked from `branch` most recently.

    The answer when nothing more direct is available: the run's work
    sits on top of an earlier run that was never accepted, so no
    ordinary branch holds its starting commit. The branch whose
    merge-base is fewest commits back is the one the work came from.
    """
    best, fewest = "", None
    for name in among:
        code, said = repo._git(f"merge-base {name} {branch}")
        if code or not said.strip():
            continue
        base = said.strip().splitlines()[0]
        code, said = repo._git(f"rev-list --count {base}..{branch}")
        if code or not said.strip().isdigit():
            continue
        distance = int(said.strip())
        if fewest is None or distance < fewest:
            best, fewest = name, distance
    return best


def _default_branch(repo: Repo, run=None) -> str:
    """The branch this run's work should go back to.

    In order: what the remote calls its HEAD, then whatever is checked
    out, then an ordinary branch holding the commit this run started
    from, then the ordinary branch its work forked from most recently.
    Branches this program made are skipped at every step - a run is
    never accepted onto another run, which is what the first version of
    this did when a checkout's HEAD happened to be an earlier run.

    The run's own branch is never the answer, whatever it is called.
    Branches this program made are skipped by name, which was enough
    while every run worked on `drydock/<id>`. A branch named anything
    else - a person's own, or one this program is asked to deliver as a
    fixture - is checked out while the work sits on it, so
    `_checked_out` offered it as the target and `onto` came back equal
    to `branch`. `standing` then read that as the work being home and
    said `accepted`, which is the one thing the top of this file says
    it must never say.

    Empty when there is no ordinary branch here at all. That is a
    refusal, not a default: picking one, or making `main`, would be this
    program deciding where somebody's work goes.
    """
    branch = getattr(run, "branch", "") if run else ""

    tried = []
    code, said = repo._git("symbolic-ref --quiet --short refs/remotes/origin/HEAD")
    if code == 0 and said.strip():
        tried.append(said.strip().split("/", 1)[-1])
    tried.append(_checked_out(repo))

    ordinary = [name for name in _ordinary_branches(repo) if name != branch]
    anchor = getattr(run, "anchor", "") if run else ""
    if anchor and ordinary:
        code, said = repo._git(f"branch --format=%(refname:short) --contains {anchor}")
        if code == 0:
            holding = {line.strip() for line in said.splitlines() if line.strip()}
            tried += [name for name in ordinary if name in holding]

    for name in tried:
        if name and name != branch and not name.startswith(MINE):
            return name
    return _nearest(repo, branch, ordinary) if branch else ""


def _commits_on(repo: Repo, branch: str, onto: str) -> list[str]:
    """The one-line log of what `branch` has that `onto` does not."""
    code, said = repo._git(f"log --no-color --oneline {onto}..{branch}")
    return [line for line in said.splitlines() if line.strip()] if code == 0 else []


def _files_between(repo: Repo, branch: str, onto: str) -> list[str]:
    code, said = repo._git(f"diff --name-only {onto}...{branch}")
    return [line for line in said.splitlines() if line.strip()] if code == 0 else []


def _ready(run) -> tuple[Repo, str, str] | Plan:
    """The repository, the run's branch and the branch to act against."""
    where = Path(run.repo)
    if not where.is_dir():
        return Plan(False, f"the project is no longer at {where}")
    repo = Repo(where)
    branch = run.branch
    if not branch:
        return Plan(False, "this run has no branch, so there is nothing to take")
    if not repo.branch_exists(branch):
        return Plan(
            False,
            f"the branch {branch} is not here any more. It may already have "
            "been accepted or discarded.",
        )
    onto = _default_branch(repo, run)
    if not onto:
        return Plan(
            False,
            "there is no ordinary branch to deliver onto here: every branch "
            "this run could find is one drydock made. Check out the branch "
            "you want the work on and try again.",
        )
    return repo, branch, onto


def accepting(run) -> Plan:
    """What `accept` would change, before anybody agrees to it."""
    ready = _ready(run)
    if isinstance(ready, Plan):
        return ready
    repo, branch, onto = ready
    if branch == onto:
        return Plan(
            False,
            f"this run's work is already on {onto}; there is nothing to merge",
        )
    commits = _commits_on(repo, branch, onto)
    if not commits:
        return Plan(
            False,
            f"{onto} already has everything on {branch}; nothing to merge",
        )
    if not repo.is_clean():
        return Plan(
            False,
            f"{repo.path} has uncommitted changes. Accepting would merge on "
            "top of them, so commit or stash first:\n" + repo.dirt(),
        )
    return Plan(
        ok=True,
        why=f"merge {branch} into {onto}, in {repo.path}",
        branch=branch,
        onto=onto,
        commits=commits,
        files=_files_between(repo, branch, onto),
    )


def discarding(run) -> Plan:
    """What `discard` would throw away, before anybody agrees to it."""
    ready = _ready(run)
    if isinstance(ready, Plan):
        return ready
    repo, branch, onto = ready
    if branch == onto:
        return Plan(
            False,
            f"this run worked directly on {onto}, so there is no branch to "
            "delete. Use git to undo it, deliberately.",
        )
    commits = _commits_on(repo, branch, onto)
    return Plan(
        ok=True,
        why=f"delete the branch {branch}, in {repo.path}. {onto} is untouched.",
        branch=branch,
        onto=onto,
        commits=commits,
        files=_files_between(repo, branch, onto),
        destroys=bool(commits),
    )


def _one_line(run) -> str:
    """The merge message: the run id, and the task in one tidy line.

    Quotes taken out of it rather than escaped. The command goes through
    `shlex.split`, so a task containing a double quote - and one did,
    quoting a truncated total as `USD 2,510~` - either closes the string
    early or raises `ValueError: No closing quotation`, which is a merge
    that fails for a reason nothing in the repository explains.

    The id stays whole wherever the task is cut, because that is what
    `standing` looks for afterwards to answer whether this run was
    accepted.
    """
    said = " ".join((run.task or "").split()).replace('"', "'").replace("\\", "")
    return f"drydock run {run.id}: {said[:60]}".strip()


def accept(run) -> tuple[bool, str]:
    """Merge the run's branch onto the branch it came from.

    Checked again here rather than trusting the plan the caller was
    shown: a tree can be made dirty between being asked and answering,
    and the check is a git call rather than an assumption.
    """
    plan = accepting(run)
    if not plan.ok:
        return False, plan.why
    repo = Repo(Path(run.repo))
    was = _checked_out(repo)
    try:
        repo._checked(f"checkout {plan.onto}")
        # --no-ff so the run is one readable thing in the history rather
        # than a handful of commits that arrived from nowhere.
        repo._checked(f'merge --no-ff --no-edit {plan.branch} -m "{_one_line(run)}"')
    except GitError as exc:
        # Back where they were. A failed merge that leaves somebody on a
        # branch they did not choose is worse than the failure.
        repo._git("merge --abort")
        if was:
            repo._git(f"checkout {was}")
        return False, f"the merge did not go through, and nothing changed: {exc}"
    return True, (
        f"merged {plan.branch} into {plan.onto}. "
        f"The branch is still here; `drydock discard` removes it."
    )


def discard(run) -> tuple[bool, str]:
    """Delete the run's branch. Nothing else is touched."""
    plan = discarding(run)
    if not plan.ok:
        return False, plan.why
    repo = Repo(Path(run.repo))
    if _checked_out(repo) == plan.branch:
        try:
            repo._checked(f"checkout {plan.onto}")
        except GitError as exc:
            return False, f"could not leave {plan.branch}: {exc}"
    # -D rather than -d. The branch is unmerged by definition when
    # somebody is discarding it, and -d refuses exactly that case - so
    # the refusal would be the tool declining to do the thing it was
    # asked, having already said what would be lost.
    code, said = repo._git(f"branch -D {plan.branch}")
    if code:
        return False, f"the branch is still here: {said.strip()[-300:]}"
    return True, f"deleted {plan.branch}. {plan.onto} was not touched."


# What a run's work is doing right now, as four answers. Said rather
# than inferred from the record: a record cannot know that somebody
# merged the branch themselves, or deleted it, or moved the project.
WAITING = "waiting"
ACCEPTED = "accepted"
GONE = "gone"
UNKNOWN = "unknown"


@dataclass
class Standing:
    """Where a run's work actually is, according to git."""

    state: str
    branch: str = ""
    onto: str = ""
    why: str = ""

    def say(self) -> str:
        return self.why


def standing(run) -> Standing:
    """Ask git where this run's work is.

    The one thing this program must never get wrong is saying work is on
    somebody's branch when it is not. So nothing here is read off the
    run record: the record says what the run did, and this says what is
    in the repository now.
    """
    where = Path(run.repo)
    if not where.is_dir():
        return Standing(UNKNOWN, why=f"the project is no longer at {where}")
    # Not a repository any more, or never was. This is printed at the
    # end of every run, so it has to answer rather than raise: the first
    # version let `GitError` out of here and took down the summary of a
    # run that had otherwise finished.
    if not (where / ".git").exists():
        return Standing(UNKNOWN, why=f"{where} is not a git repository")
    repo = Repo(where)
    branch = run.branch
    try:
        return _standing(repo, run, branch)
    except GitError as exc:
        return Standing(UNKNOWN, branch, why=f"git could not say: {exc}")


def _standing(repo: Repo, run, branch: str) -> Standing:
    onto = _default_branch(repo, run)
    if not repo.branch_exists(branch):
        if onto and _merged_here(repo, onto, run.id):
            return Standing(
                ACCEPTED,
                onto=onto,
                why=f"accepted onto {onto}, and the branch has been removed",
            )
        return Standing(
            GONE,
            onto=onto,
            why=f"the branch {branch} is not here. It was discarded, or removed by hand.",
        )
    if onto and _merged_here(repo, onto, run.id):
        return Standing(
            ACCEPTED, branch, onto, f"accepted onto {onto}. The branch is still here."
        )
    if not onto:
        return Standing(
            UNKNOWN, branch, why=f"on {branch}. No ordinary branch here to put it on."
        )
    if not _commits_on(repo, branch, onto):
        return Standing(
            ACCEPTED, branch, onto, f"{onto} already has everything on {branch}"
        )
    return Standing(WAITING, branch, onto, f"on {branch}, not on {onto} yet")


def _merged_here(repo: Repo, onto: str, run_id: str) -> bool:
    """Whether this branch's history contains this program's own merge.

    `accept` writes the run id into the merge message, which makes this
    answerable after the branch itself is gone.
    """
    code, said = repo._git(
        f'log --no-color --format=%s -n 400 {onto} --grep "run {run_id}"'
    )
    return code == 0 and bool(said.strip())
