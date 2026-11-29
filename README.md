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

### One agent, or a plan first

A `fast` run hands the task to one Claude Code session with no planning
call in front of it. Measured on a multi-file refactor, the planning call
spent 253 seconds deriving facts the engineer then derived again for
itself over 17 files — about forty per cent of the wall clock on work that
survived only as something re-read.

`balanced` and `deep` still plan, because a plan is a second reading by
somebody whose job is to read, and that is worth paying for when being
wrong is expensive. A sentence naming a migration, authentication, money
or a dropped table is raised to `deep` whatever its length, so it gets a
plan even if you asked for `fast`.

The way back, on any profile:

```sh
DRYDOCK_PLANNED=1 uv run drydock do --repo ~/code/my-project "..."
```

`drydock do` says which of the two it took, and why, before it starts.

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

Nine stations. Four of them can refuse, and two of those are code rather
than a model.


| Station | What it does | Can refuse |
|---|---|---|
| **Analyst** | Reads the repository and reports what is there | |
| **Architect** | Chooses the toolchain and the shape | |
| **Designer** | Decides the palette, type and composition before anything is built | |
| **Planner** | Turns it into items: as few as the work honestly needs, each one a working state | |
| **Engineer** | Writes one item. Can stop and ask the planner a question rather than guess | |
| **Verifier** | Builds it and runs the suite, and compares the test count to the baseline | ✓ code |
| **Inspector** | Reads the diff for silenced tests, weakened assertions, committed secrets, and files whose bytes do not match their extension | ✓ code |
| **Reviewer** | Reads the diff against what the item said it would do | ✓ |
| **Critic** | Renders the page in a headless browser and looks at it, at phone and desktop width | ✓ |

The Critic exists because a page can pass every test and still be wrong. It
has caught an hours table that rendered seven day names and no times: the
markup was correct, the times were near-black on a black ground, and no test
can see that.

## What was asked, and who checked it

A green suite says the suite is green. It does not say the thing you asked
for was done, and the two were being reported as one thing. Measured: a run
delivered a refactor whose sixty-three golden files matched byte for byte
and whose thirty-one tests passed, and left the setting it was asked to
consolidate written down in two files. Every gate passed. Every gate was
right. None of them was asked the question.

So the engineer supplies a requirement, a kind and a pointer, and never a
status. The status is computed from what drydock could do with that pointer
itself:

| | |
|---|---|
| **check passed** | drydock ran this and it held |
| **check failed** | drydock ran this and it did not — the only thing that stops an item |
| **self-reported** | the engineer names a test drydock cannot scope to one test here |
| **not verified** | nothing drydock can run, said plainly rather than executed because an agent asked |

An entry also says where its evidence came from — a check drydock owns, a
test that was already here, or a test written by the item that produced it.
All three can pass; they are not the same evidence. Nothing is executed
because an agent supplied it: a pointer has to be a test file inside the
repository, with no spaces, no leading dash and nothing a shell would read
as a second command.

## Two things it does that other tools do not

**It reverts.** A change that fails verification is undone before the next
one starts, so the repository is never left in a state nobody checked. Other
agents report the failure and leave the files where they are.

**It detects a weakened test.** Not "it reviews the diff" — it counts. If an
item removes a test, adds a `skip`, or turns an assertion into a tautology,
that is matched in the diff and the item goes back, whatever the suite says.

## How much it does before it starts

Not every request needs a plan, and some need one whatever they look like.
The depth is chosen before any model is called, by reading the sentence and
the repository, and it is shown and can be overruled.

| | |
|---|---|
| **Automatic** | reads the request and the repository, then picks |
| **No plan** | starts now. Build, tests and the scope check still run |
| **Plan first** | a brief, acceptance criteria, and your approval |
| **Extra careful** | more time, three attempts, work split further |

A sentence naming a migration, authentication, money or a dropped table has
a floor under it and gets a plan whatever its length, because a short
sentence about a dangerous thing reads exactly like a short sentence.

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
- each item that landed, with its commit
- what each of the four gates said about each commit
- what was planned and did not land, and why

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
