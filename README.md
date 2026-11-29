<p align="center"><img src="brand/wordmark.png" alt="Drydock" width="420"></p>


A crew of agents changes a codebase, and proves the result still works.

The hard part of handing work to a model is not getting it to write code. It
is knowing whether what came back is real. drydock answers that
mechanically: every change is one commit, every commit is checked by four
gates before it is allowed to stay, and anything that fails one is reverted
before the next change begins. Nothing lands on your default branch, and
nothing lands at all by being asserted.

It runs locally and drives the Claude Code CLI you are already signed in to.

**Where this is.** Being worked on, in the open, and used on real jobs while
it is built — most of what is in here was written because a run went wrong
in a way nobody could see. It is harness engineering rather than a model
project: the interesting part is not asking a model for code, it is what
the program around it does with the answer. Expect the behaviour to move.

## Quick start

drydock drives the Claude Code CLI you are already signed in to. There is
nothing else to configure.

```sh
# Claude Code, signed in. drydock uses your subscription, not an API key.
claude --version

# drydock itself, from a checkout
git clone <this repo> && cd drydock && uv sync

# one command: read the project, decide what to change, do it, check it
uv run drydock do --repo ~/code/my-project "the invoice total rounds wrong, fix it"
```

It ends with a block like this:

```
run 20261129-120800
  task      total() in till.py rounds each line before adding them up, so a
            basket of three identical lines comes to a penny more than it
            should. Round the total once, at the end.
  project   /Users/you/code/till
  work      on drydock/20261129-120800, not on main yet
  items     1 done of 1 item(s)
  files     till.py
  checks    build, tests passed
  evidence  4 check passed
  boundary  seatbelt: a file outside the project was refused and the project
            was readable, both measured just now

  next
    git -C /Users/you/code/till diff main...drydock/20261129-120800
      read the change
    drydock accept --run 20261129-120800     put it on main
    drydock discard --run 20261129-120800    throw the branch away
    drydock show --run 20261129-120800       print this again
```

That is a real run: sixty-seven seconds, one worker, no planning call, and
the change is on its own branch with the suite green on it.

Nothing is on your branch until you say so:

```sh
uv run drydock accept     # merges the run's branch onto the branch it came from
uv run drydock discard    # deletes that branch and nothing else
uv run drydock show       # the block above, for any run
```

Both ask before they do anything, and both print what they would change
first — which branch, how many commits, which files. Neither pushes,
opens a pull request, or touches a remote; `accept` is a local
`merge --no-ff` and it refuses while your tree is dirty. In a script,
`--yes` is the only way through.

Every change is one commit on a branch of its own. A change that fails a
gate is reverted before the next one starts, and nothing lands on your
default branch.

`drydock do` is `survey`, `plan` and `run` in one. The three still exist
and still work separately when you want to read a plan before it runs.

### One agent, from the sentence to the branch

A run is one Claude Code session that owns the whole task. It reads the
repository, decides what the change is, makes it, and checks its own work
as it goes. There is no survey, no planner, no item decomposition and no
second worker - nothing asks a model anything before the work starts.

When it stops, drydock reads what is actually in the repository and
verifies that: the build, the suite against the count from before, and the
diff read for tests that were removed, skipped or weakened. If a gate
refuses, the specific output goes back to **the same session** - resumed,
with its context - for a bounded correction. If a gate still refuses after
that, the work is reverted and the reason names the gate.

Work is reverted only when a code gate refuses it. That is the whole
rule. A missing report is not a refusal, a used-up turn budget is not a
refusal, and no model's opinion is a refusal.

The profile changes what a run may spend, not how it runs:

| | turns | clock | corrections | the page is looked at |
|---|---|---|---|---|
| **fast** | 120 | 20 min | 1 | once, at the end |
| **balanced** | 160 | 30 min | 1 | at the end |
| **deep** | 240 | 45 min | 2 | at the end |

A sentence naming a migration, authentication, money or a dropped table is
raised to `deep` whatever was asked for. Same architecture, more
correction.

The way back to the old architecture - the survey, the planner, the item
loop, the automatic splitting - on any profile:

```sh
DRYDOCK_PLANNED=1 uv run drydock do --repo ~/code/my-project "..."
```

#### Why it works this way

A real job, 29 November 2026. The engineer built a food-truck site, got
twenty-seven tests passing, started the project, looked at the rendered
page at two widths, found two real problems, fixed them, re-ran the suite,
and wrote its report saying `done: true`.

Drydock threw all of it away, split the task into three, and started a new
worker that began by reading the repository again.

The cause was one line. The session transcript holds 65 assistant messages
and 43 tool results, and exactly one tool call in it was never executed:
the last one, `Write .drydock-report.json`. The turn cap was sixty; the
report was the sixtieth turn. drydock read the missing file as a failed
item, reverted the work, asked a model whether the task could be split,
and split it.

Every step did what it was written to do. The architecture was wrong: the
only channel for "did it work" was a file the agent had to write as its
last act, and the turn cap could delete that act. So the channel is gone -
what was done is read from the repository, and the report is read when it
is there.

### Money

Dollar amounts are out of the normal output: drydock runs on a Claude
subscription and a per-run figure read as a bill nobody is being sent.
The numbers are still recorded per station and per run. `DRYDOCK_SHOW_COST=1`
prints them.

### Where things are kept

`DRYDOCK_HOME` (default `~/.drydock`) holds run records, previews and this
program's own state. Set it to keep several checkouts apart:

```sh
DRYDOCK_HOME=~/.drydock-work uv run drydock do --repo ... "..."
```

Run records written before this existed are still read from the checkout's
own `runs/` directory.

### What the sandbox does and does not do

A worker runs under Claude Code's own operating-system sandbox, on by
default: its home directory is closed for reading, writes are confined to
the project, and a hook refuses any file tool pointed outside it. Verified
by running it - a file in `~` is refused through the Read tool, through
`cat`, and through `python -c "open(...)"`.

Before any worker starts, drydock proves the boundary rather than
trusting the setting: it writes a file in your home directory outside the
project, runs the profile a worker runs under, and tries to read it with
`/bin/cat`. The read has to fail, and the project has to stay readable — a
profile that denies everything is a broken build, not a boundary. What was
measured is printed with the run and kept on its record, so a run read
back next week says what was true when it ran rather than what is true
now. On macOS, a boundary that is measurably absent stops the run.

Three limits worth knowing before you point it at anything sensitive:

- **The proof is of the kernel, not of Claude Code's parser.** A `sandbox`
  block Claude Code does not recognise is ignored without an error, and
  its `system/init` event — which names its tools, its model, its agents
  and its skills — says nothing about the sandbox, so the question cannot
  be put to the thing being confined. What the proof removes is the other
  half: a machine where the mechanism does not work at all.
- **It cannot be proven on Linux yet.** The boundary there is Claude
  Code's bubblewrap and nothing outside Claude Code can test it. That is
  reported as `not proven` rather than implied to hold.
  `DRYDOCK_BOUNDARY=strict` refuses to run where it cannot be proven.
- **Outside your home directory is readable.** `/etc`, `/usr`, `/tmp` and
  mounted volumes are not closed; closing them stops every process from
  starting.
- **`DRYDOCK_NETJAIL=1` adds the rest, and is off by default.** It wraps
  the whole worker process rather than its shell commands, and closes the
  network except for package registries and the Anthropic API. It is macOS
  only, and it raises rather than running unconfined if it cannot be built.

## The problem it is built around

An agent that edits a repository can make the suite green four ways:

1. Fix the code. The only one anybody wants.
2. Change the test to match the bug.
3. Delete the test.
4. Add `@Disabled`, `skip`, `xfail`, or `return` at the top of the body.

Three of those look identical to the first in a terminal, in a diff summary,
and in a chat reply saying "all tests pass". So the suite is counted before
the work starts and counted again after, per item, and an item that leaves it
smaller is reverted. Silencers are matched in the diff directly. It is not a
prompt asking the model to behave; it is arithmetic over two numbers.

## The crew

One agent does the work. Four things check it, and two of those are code.

| | What it does | Can refuse |
|---|---|---|
| **the agent** | Reads the repository, decides what the change is, makes it, tests it, looks at it | |
| **Verifier** | Builds it and runs the suite, and compares the test count to the baseline | ✓ code |
| **Inspector** | Reads the diff for silenced tests, weakened assertions, committed secrets, and files whose bytes do not match their extension | ✓ code |
| **Evidence Ledger** | Weighs what the agent claimed: runs the tests it named, and says `check passed`, `self-reported` or `not verified` for each requirement | reports |
| **Critic** | Renders the finished page in a headless browser and looks at it, at phone and desktop width | reports |

The Critic exists because a page can pass every test and still be wrong. It
has caught an hours table that rendered seven day names and no times: the
markup was correct, the times were near-black on a black ground, and no
test can see that. It reads rather than refuses now - what it finds goes to
the person and, when a gate has also refused, into the correction.

### The legacy crew, behind the flag

`DRYDOCK_PLANNED=1` runs what this program was until 29 November 2026:
nine stations, of which four of them can refuse, and two of those are
code. It is kept because a path that worked for months should not be
deleted on the strength of the runs that replaced it.

| Station | What it does | Can refuse |
|---|---|---|
| **Analyst** | Reads the repository and reports what is there | |
| **Architect** | Chooses the toolchain and the shape | |
| **Designer** | Decides the palette, type and composition before anything is built | |
| **Planner** | Turns it into items: as few as the work honestly needs, each one a working state | |
| **Engineer** | Writes one item. Can stop and ask the planner a question rather than guess | |
| **Verifier** | Builds it and runs the suite, and compares the test count to the baseline | ✓ code |
| **Inspector** | Reads the diff for silenced tests, weakened assertions and committed secrets | ✓ code |
| **Reviewer** | Reads the diff against what the item said it would do | ✓ |
| **Critic** | Renders the page in a headless browser and looks at it | ✓ |

What replaced them is in `src/drydock/lifecycle.py`, which begins with the
run that caused it.

## Two things it does that other tools do not

**It reverts.** A change that fails verification is undone before the next
one starts, so the repository is never left in a state nobody checked. Other
agents report the failure and leave the files where they are.

**It detects a weakened test.** Not "it reviews the diff" — it counts. If an
item removes a test, adds a `skip`, or turns an assertion into a tautology,
that is matched in the diff and the item goes back, whatever the suite says.

## How much it spends before it starts

Nothing. There is no reading stage, no planning call and no classifier: the
first model request a run makes is the agent starting the work.

What is decided beforehand is what the run may spend, and that is read off
a profile and the sentence. A sentence naming a migration, authentication,
money or a dropped table has a floor under it and is raised to `deep`
whatever was asked for, because a short sentence about a dangerous thing
reads exactly like a short sentence. Raising it buys more correction and a
longer clock - not a different program.

## Two that took measuring

**The Critic is given the whole page**, at two widths, not the window the
page opened in. A hero set to `100svh` used to fill both pictures, so every
page was judged by its top. Colour is resolved by the browser rather than
parsed, so `oklch()` is measured rather than guessed at — and a colour that
cannot be resolved is reported as unmeasured, because a ratio computed from
a colour nobody read is worse than no ratio.

**A refused item is thrown away**, which is what makes the rollback
affordable — but the tree is written into the object database first, so
`git show` reads it back afterwards. A site that worked, with sixteen
passing tests, was once discarded and gone because nothing had been staged.

## What a finished run leaves behind

A branch — `drydock/<run id>` — with one commit per item, and nothing on
your own branch until you accept it. `drydock accept` merges it locally;
`drydock discard` deletes the branch; `drydock show` prints where the work
is, asked of git rather than read off the record, so a branch you merged
yourself is never reported as still waiting.

Nothing is pushed anywhere unless you ask. A push is the one thing drydock
cannot undo for you, so opening a pull request is a button at the end of a
run and a setting that starts off. When you do ask, its body is the
evidence rather than a summary:

- the test count before any of this, and now
- the commit, and what changed in it
- what each gate said about it, and what the evidence ledger made of
  every requirement the agent claimed
- what the agent noticed and deliberately left alone

The diff is the description of the change. The body is the part a reviewer
cannot get from the diff.

## Running it

Needs Python 3.13, [uv](https://docs.astral.sh/uv/), and the
[Claude Code CLI](https://claude.com/claude-code) signed in. `gh` as well, if
you want pull requests opened.

```bash
uv sync
uv run drydock app          # http://127.0.0.1:8400
```

Then say what you want in plain language. There are commands — `/new`,
`/do`, `/fix`, `/ask`, `/audit`, `/migrate`, `/upgrade`, `/check` — but you
do not have to type them. What you write is routed by reading it, with a
regular expression rather than a model call.

A finished job offers the same two buttons the command line offers —
put it on your branch, or throw the branch away — and asks twice before
either. Opening a job from two days ago offers them too.

There is a CLI that runs the same stages one at a time: `drydock --help`.

## Confinement

A worker is started with a `PreToolUse` hook that resolves the real path of
every file it touches and blocks anything outside the repository it was
given. This is not the permission list: `--allowedTools` pre-approves, it
does not restrict, and a deny pattern broad enough to cover the parent
directory also covers the repository. The hook was written after an Analyst,
given an empty folder, read drydock's own source to find something to report.

The shell goes through it too, which it did not at first: one command, no
substitution or expansion, a name on a short list, and every argument
resolved before it runs. `..` is the obvious way out and a symlink is the
boring one.

A worker also does not inherit the settings around it. Claude Code walks up
from the working directory and loads every `CLAUDE.md` it passes — a nested
`.git` does not stop it, which was measured rather than assumed — so a job
about a restaurant website was being handed this repository's instructions
to its own agent. And an API key in the shell is removed from the
environment the worker runs in.

## Skills

A skill is one Markdown file with sections addressed to individual stations,
so the planner and the engineer are handed different parts of it. They carry
what does not come from reading the repository: `greenfield`, `web-design`,
`migration`, `dependency-upgrade`. A section no station reads is reported at
load rather than dropped in silence, which is how three of them turned out
to have been going nowhere.

## Tests

```bash
uv run pytest -q
```

Three thousand-odd, and they are mostly about failures that looked like
successes: a green suite whose test count could not be read, a finished item
thrown away for want of a report, a design decision that never reached the
engineer who writes the CSS, a resumed run that quietly dropped the skills it
was working under.

### End to end, once

```bash
uv run python smoke.py          # work it, accept it
uv run python smoke.py discard  # work it, throw it away
uv run python smoke.py office   # the same job through the application
```

Builds a repository with one failing test in it, runs `drydock do` against
it, and then checks every claim against git and pytest rather than against
what drydock said: the branch exists, the commit is on it, `main` is
untouched until the accept, the previously failing test passes on the
branch, the merge is a merge, and the suite passes on `main` afterwards.
`office` runs the same job through the application's own endpoints - start
it, read it back, refuse to accept it without confirming, then accept it -
which is the half a browser would be driving. One real model call either
way, so it is not something to run in a loop.

`scenario.py` is the smaller one: a hand-written plan through one item,
for checking a change to the loop itself.

## Built with

Python 3.13 · FastAPI · server-sent events · the Claude Code CLI as the
worker · git worktrees for items that can run at the same time · headless
Chrome for the Critic · no database.
