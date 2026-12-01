<p align="center"><img src="brand/wordmark.png" alt="Drydock" width="420"></p>

An agent changes your codebase. Drydock decides whether to keep the change.

The hard part of handing work to a model is not getting it to write code.
It is knowing whether what came back is real. Drydock answers that
mechanically: the work happens on a branch of its own, the result is read
out of the repository rather than off the agent's report, and nothing
reaches your branch until you say so.

It runs locally and drives the Claude Code CLI you are already signed in
to. No API key, no account, no service.

```sh
drydock do --repo ~/code/my-project "the invoice total rounds wrong, fix it"
```

**Where this is.** Version 0.1, used on real work while it is built. macOS
is the platform it is verified on. Expect behaviour to move.

---

## Contents

- [Why you would use it](#why-you-would-use-it)
- [Install](#install)
- [First run](#first-run)
- [The desktop app](#the-desktop-app)
- [Signing in](#signing-in)
- [The command line](#the-command-line)
- [The Office](#the-office)
- [Reviewing, accepting and discarding](#reviewing-accepting-and-discarding)
- [How a run actually works](#how-a-run-actually-works)
- [What gets checked](#what-gets-checked)
- [The security boundary](#the-security-boundary)
- [Where things are kept](#where-things-are-kept)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

---

## Why you would use it

You already have a coding agent. What you do not have is a way to tell a
finished job from a confident one.

**The work is isolated.** Every run happens on its own git branch. Your
default branch is not touched, your working tree is not touched, and a run
that goes wrong costs you a branch deletion.

**The result is measured, not reported.** When the agent stops, drydock
builds the project, runs the suite and compares the count against what it
was before, and reads the diff for tests that were removed, skipped or
weakened. If a check refuses, the specific failure goes back to the same
session for a bounded correction. If it still refuses, the work is
reverted and the reason names the check.

**You are told what was not checked.** The evidence ledger lists every
requirement in your sentence next to who verified it — a test, a diff
read, or the agent's own word. "On the agent's word" is kept visibly
separate from "measured", because collapsing the two is what makes an
agent look more finished than it is.

### The problem it is built around

An agent that edits a repository can make the suite green four ways:

1. Fix the code. The only one anybody wants.
2. Change the test to match the bug.
3. Delete the test.
4. Add `@Disabled`, `skip`, `xfail` or `return` at the top of the body.

Three of those look identical to the first in a terminal, in a diff
summary, and in a chat reply saying "all tests pass". So the suite is
counted before the work starts and counted again after, and work that
leaves it smaller is reverted. Silencers are matched in the diff
directly. It is not a prompt asking the model to behave; it is arithmetic
over two numbers.

---

## Install

### What you need

| | |
|---|---|
| **macOS** | Verified. The filesystem boundary is proven before every run |
| **Linux** | Runs, but the boundary cannot be proven from outside Claude Code |
| **Windows** | Not supported, not tested |
| **Python** | 3.13 or later |
| **git** | Any recent version |
| **Claude Code** | Installed and signed in — drydock uses your subscription |
| **GitHub CLI** | Optional. Only to push a branch or open a pull request |

### Install drydock

With [uv](https://docs.astral.sh/uv/), which fetches the right Python for
you:

```sh
uv tool install git+https://github.com/gyetisken/drydock
```

Or from a checkout, for development:

```sh
git clone https://github.com/gyetisken/drydock
cd drydock
uv sync
uv run drydock --help
```

To upgrade:

```sh
uv tool upgrade drydock
```

### Install what it drives

```sh
npm install -g @anthropic-ai/claude-code    # the agent itself
brew install gh                             # optional, for pushing branches
```

---

## First run

```sh
drydock setup
```

It walks through everything drydock needs from this machine: what is
missing and the line to paste for it, then Claude Code's own login if you
are not signed in, then GitHub if you want it, then which project to open
on. It installs nothing itself — the install lines are one copy-paste
each — and it remembers that you have been through it, so it is asked
once.

The Office asks the same questions on its first launch, reading the same
answers, so it does not matter which one you start with.

To see the checks without the walk:

```sh
drydock doctor
```

```
what drydock needs from this machine

  ok    Python               3.13
  ok    git                  git version 2.50.1
  ok    Claude Code          2.1.237 (Claude Code)
  ok    Claude Code flags    every flag drydock passes was accepted
  ok    Claude sign-in       your name · max plan
  ok    Filesystem boundary  macOS seatbelt, proven before each run
  ok    Local data           /Users/you/.drydock
  ok    GitHub CLI           ✓ Logged in to github.com account you

drydock can run a job here.
```

Both exit non-zero when something required is missing, so either works as
the first line of a setup script. Lines marked `note` are optional things
drydock cannot do yet — a missing GitHub CLI means no pushing, and
everything local still works. `DRYDOCK_SKIP_SETUP=1` turns the prompt off
entirely.

Then point it at a project:

```sh
drydock do --repo ~/code/my-project "the invoice total rounds wrong, fix it"
```

---

## Signing in

### Claude

Drydock has no credential of its own. It starts the `claude` binary on
your PATH, and the work is billed to whatever subscription that is signed
in to.

If `drydock doctor` says you are not signed in:

```sh
claude
```

and follow the browser login. That is Claude Code's own OAuth flow;
drydock is not part of it. There is no API-key mode and no key to paste.

Drydock never reads, copies or stores a token. The sign-in check reads one
thing: the display name and plan from `~/.claude.json`, the account record
Claude Code keeps beside its settings. The token file is not opened.

### GitHub

Optional, and only for publishing. Running, checking and accepting onto
your own branch all work with no GitHub login at all.

```sh
gh auth login
```

Drydock asks `gh` to act on your behalf and never handles a token itself.
No personal access token is stored in drydock or in this repository.

---

## The command line

```sh
drydock setup                               # first-time setup, step by step
drydock doctor                              # can this machine run it
drydock do --repo <path> "<what to do>"     # read, decide, do, check
drydock show --run <id>                     # everything a finished run left
drydock accept --run <id>                   # merge the run's branch
drydock discard --run <id>                  # delete the run's branch
drydock app                                 # open the Office
drydock skills                              # what skills are installed
```

Useful flags on `do`:

| Flag | What it does |
|---|---|
| `--profile fast\|balanced\|deep` | How much the agent may spend. Default `fast` |
| `--minutes N` | End the run after this long, whatever it is doing |
| `--skill NAME` | Hand the agent a skill (see `drydock skills`) |
| `--model NAME` | Override the model. Defaults to `opus` |

---

## The Office

A local web interface over the same thing:

```sh
drydock app              # or: drydock app --port 8899
```

It runs on your machine only and is not exposed to the network.

The Office shows a run as it happens, keeps a history of past runs, and
gives you the same review and delivery actions as the command line.

It is a **localhost web application, not a packaged desktop app**. There
is no `.app` bundle to install, closing the browser does not stop the
server, and there are no automatic updates. Stop it with Ctrl-C in the
terminal that started it.

The Office holds whatever code it started with. If you upgrade drydock
while it is running, restart it; the page says when what it is running is
older than what is on disk.

---

## The desktop app

A macOS window around the same Office, so drydock is a thing in the Dock
rather than a terminal you have to leave open.

```sh
./desktop/build.sh              # -> desktop/build/Drydock.app  (~110MB)
open desktop/build/Drydock.app
```

**It carries its own Python and its own drydock.** Nobody needs to
install Python, uv or the drydock command line to launch it — drag the
bundle somewhere and open it. Inside are a relocatable standalone
CPython and drydock's packages in a plain directory on `PYTHONPATH`;
there is no virtual environment and no console script in there, because
both of those bake in the path they were built at and break on the first
copy.

Building it needs the Xcode Command Line Tools and uv. Neither is needed
to run the result.

```sh
./desktop/build.sh --thin       # the window only, ~1MB, builds in seconds
```

The thin build uses whatever drydock is installed on the machine, which
is what you want while working on drydock itself: it picks up your
checkout instead of a copy frozen at build time.

**Claude Code is not bundled.** It has its own installer, its own
updater and its own browser login, so a copy inside the app would be a
second one to sign in to. First-run setup detects it and says what to
type.

**It is not sandboxed, deliberately.** drydock proves its filesystem
boundary by running `sandbox-exec` itself, and an App-Sandboxed process
cannot — the boundary would be lost silently. It also has to read
whichever repository you point it at. So the bundle carries no App
Sandbox entitlement and runs with your permissions, exactly as the
command line does. Verified by running `drydock doctor` from inside the
launched bundle: the boundary proves there, with the same sentence.

**It is signed ad-hoc, which is enough for the machine that built it and
not enough to hand to anybody else.** A copied bundle is stopped by
Gatekeeper on a machine that did not build it. Distributing it needs an
Apple Developer ID certificate and notarisation, and this repository has
neither — so there is no download, and building it yourself is the only
way to have it.

What has been measured: the bundle copied out of its build directory,
with the drydock command line uninstalled and nothing on PATH, launches,
serves the Office, runs entirely from the Python inside it, and proves
the filesystem boundary. What has not: a second Mac.

---

## Reviewing, accepting and discarding

A finished run leaves a block like this:

```
run 20261201-104709
  task      the invoice total rounds wrong, fix it
  project   /Users/you/code/my-project
  work      on drydock/20261201-104709, not on main yet
  items     1 done of 1 item(s)
  files     till.py, tests/test_till.py
  checks    build, tests passed
  evidence  4 check passed, 1 not verified
  boundary  seatbelt: a file outside the project was refused and the
            project was readable, both measured just now

  next
    git -C /Users/you/code/my-project diff main...drydock/20261201-104709
      read the change
    drydock accept --run 20261201-104709     put it on main
    drydock discard --run 20261201-104709    throw the branch away
    drydock show --run 20261201-104709       print this again
```

Below it, the evidence ledger names every requirement and who checked it.

In the Office, **open this job** on any past run shows the same thing: what
changed, the checks, the boundary proof, the ledger split into what was
measured and what is on the agent's word, and the `git diff` that reads
the whole change.

### What accept and discard do to git

| | Git effect |
|---|---|
| **accept** | `merge --no-ff` of the run's branch onto the branch it came from. The run's branch is **not** deleted. No history is rewritten. Nothing is pushed |
| **discard** | Deletes the run's branch. Your branch is untouched |

Both refuse until confirmed — `--yes` on the command line, a second press
in the Office. `accept` also refuses while your working tree is dirty,
rather than merging on top of uncommitted work. Neither one pushes, opens
a pull request, or touches a remote.

---

## How a run actually works

A run is **one Claude Code session that owns the whole task**. It reads
the repository, decides what the change is, makes it, and checks its own
work as it goes. There is no survey pass, no planner, no decomposition
into items and no second agent — nothing asks a model anything before the
work starts.

When the session stops, drydock reads what is actually in the repository.
If a check refuses, the specific output goes back to **the same session**,
resumed with its context, for a bounded correction. If a check still
refuses after that, the work is reverted and the reason names the check.

Work is reverted only when a code check refuses it. A missing report is
not a refusal, a used-up turn budget is not a refusal, and an opinion is
not a refusal.

### FAST, BALANCED and DEEP

The profile decides **what the agent may spend**, not how the work is
reached. All three run the same single-agent lifecycle.

| Profile | Turns | Minutes | Corrections |
|---|---|---|---|
| `fast` (default) | fewest | fewest | 1 |
| `balanced` | more | more | 1 |
| `deep` | most | most | most |

**DEEP's current limitation:** it is a larger allowance and nothing more.
It does not add reviewers, a second opinion, a planning pass or any
different checking. If you were expecting "deep" to mean a structurally
more careful run, it does not yet. A `deep` run and a `fast` run differ
only in how long the same agent may keep going.

Some kinds of work raise the profile on their own — a migration, a change
to authorization, anything touching money or deleting data. The raise is
printed with its reason. It only ever raises.

### The legacy planner

`DRYDOCK_PLANNED=1` restores what drydock was before the single-agent
rewrite: a survey pass, a planner, and nine stations.
Four of them can refuse, and two of those are code.
It is kept because a path that worked for months should not be deleted on
the strength of the runs that replaced it. It is not the default, and is
not where new work goes.

<details>
<summary>The nine stations</summary>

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

</details>

---

## What gets checked

| Check | What it reads | Can revert |
|---|---|---|
| **Verifier** | Builds the project, runs the suite, compares the test count to before the run | ✓ |
| **Inspector** | Reads the diff for removed, skipped or weakened tests, committed secrets, and files whose bytes do not match their extension | ✓ |
| **Evidence Ledger** | Runs the tests the agent named, and marks each requirement `check passed`, `self-reported` or `not verified` | reports |
| **Critic** | Renders a finished page in a headless browser and looks at it, at phone and desktop width | reports |

Only the first two can revert work. The ledger does not judge — it records
who checked what, so that "the agent said so" never reads as "it was
verified".

The Critic exists because a page can pass every test and still be wrong.
It has caught an hours table that rendered seven day names and no times:
the markup was correct, the times were near-black on a black ground, and
no test can see that.

---

## The security boundary

A worker runs under Claude Code's own operating-system sandbox: its home
directory is closed for reading, writes are confined to the project, and a
hook refuses any file tool pointed outside it.

**On macOS, drydock proves the boundary rather than trusting the setting.**
Before any worker starts, it writes a file in your home directory outside
the project, runs the same sandbox profile a worker runs under, and tries
to read that file with `/bin/cat`. The read must fail and the project must
stay readable — a profile that denies everything is a broken build, not a
boundary. What was measured is printed with the run and kept on its
record. A boundary that is measurably absent stops the run.

Four limits worth knowing before you point this at anything sensitive:

- **The proof is of the kernel, not of Claude Code's parser.** A sandbox
  block Claude Code does not recognise is ignored without an error, and
  nothing it reports says whether the sandbox took. What the proof removes
  is the other half: a machine where the mechanism does not work at all.
- **It cannot be proven on Linux.** The boundary there is Claude Code's
  bubblewrap, and nothing outside Claude Code can test it. Drydock reports
  `not proven` rather than implying it holds. `DRYDOCK_BOUNDARY=strict`
  refuses to run where it cannot be proven.
- **Outside your home directory is readable.** `/etc`, `/usr`, `/tmp` and
  mounted volumes are not closed; closing them stops every process from
  starting.
- **The network is open unless you close it.** `DRYDOCK_NETJAIL=1` wraps
  the whole worker process and closes the network except for package
  registries and the Anthropic API. macOS only, off by default, and it
  raises rather than running unconfined if it cannot be built.

---

## Where things are kept

`DRYDOCK_HOME`, default `~/.drydock`, holds run records, previews and
drydock's own settings. Nothing is written inside your project except the
run's own branch.

```sh
DRYDOCK_HOME=~/.drydock-work drydock do --repo ... "..."
```

| Variable | What it does |
|---|---|
| `DRYDOCK_HOME` | Where run records and settings live. Default `~/.drydock` |
| `DRYDOCK_SKILLS` | Use your own skills directory instead of the four that ship |
| `DRYDOCK_BOUNDARY=strict` | Refuse to run where the boundary cannot be proven |
| `DRYDOCK_NETJAIL=1` | Close the network around the worker (macOS only) |
| `DRYDOCK_PLANNED=1` | Restore the legacy planner |
| `DRYDOCK_SHOW_COST=1` | Print dollar figures, which are otherwise kept out |
| `DRYDOCK_SKIP_SETUP=1` | Never prompt for first-time setup |

---

## Known limitations

Honest about which is which:

**Verified working** — macOS on Apple silicon: install from a wheel into a
clean environment, the CLI run from an unrelated directory, the Office
with its assets, a task from one sentence through to a merge, and the
boundary proof.

**Implemented but not independently tested** — Linux. The code paths exist
and the boundary reports itself as unproven there, but no run has been
made on a Linux machine. Intel macs are untested.

**Not implemented** — Windows. No automatic updates. No published package
on PyPI or Homebrew, so installation is from git. No signed or notarised
desktop build: the app is self-contained and runs where it was built, but
a copy will not open on a Mac that did not build it until it is signed
with a Developer ID and notarised.

Other things to know:

- **Drydock cannot promise the agent did the right thing.** It can promise
  the build passes, the suite passes, the test count did not drop, and no
  test was weakened. Whether the change is what you meant is what the diff
  and the ledger are for.
- **One repository at a time.** There is no multi-repository run.
- **No licence yet.** Nothing in this repository grants permission to use
  it. That is a thing to settle before relying on it.

---

## Troubleshooting

**`drydock: command not found`**
`uv tool install` puts it in `~/.local/bin`. Add that to your PATH, or run
it as `uv run drydock` from a checkout.

**`the claude command is not on PATH`**
`npm install -g @anthropic-ai/claude-code`, then `drydock doctor` again.

**`not signed in`**
Run `claude` and follow the browser login. Drydock uses that session; it
has no login of its own.

**A run fails immediately with a flag error**
Your Claude Code is older than the flags drydock passes.
`npm install -g @anthropic-ai/claude-code@latest`, then `drydock doctor`.

**`there is no ordinary branch to deliver onto here`**
Every branch in the repository is one drydock made. Check out the branch
you want the work on and try again.

**`<project> has uncommitted changes`**
`accept` refuses to merge on top of uncommitted work. Commit or stash
first.

**The desktop app says drydock is not installed**
It looks in `~/.local/bin`, Homebrew's bin, and then your login shell's
PATH. If `uv tool install` put it somewhere else, either add that to your
PATH or symlink it into `~/.local/bin`.

**The desktop app opens and nothing loads**
Run `drydock doctor` in a terminal — the window is a wrapper and the
answer is the same as it would be on the command line.

**The Office shows an old version**
It keeps the code it started with. Stop it with Ctrl-C and start it again.

**The Office will not start — port in use**
`drydock app --port 8899`.

**A run stopped and left a branch behind**
Nothing is lost. `drydock show --run <id>` prints what it did, and
`drydock discard --run <id>` removes the branch.

---

## Development

```sh
git clone https://github.com/gyetisken/drydock
cd drydock
uv sync

uv run pytest -q                 # the suite: no model, no network, no cost
uv run ruff check src tests
uv run ruff format --check src tests
```

The suite is deterministic and runs without a Claude installation,
credentials, a network or a paid call.

Three end-to-end scripts each make one real model call, which is the point
of them:

```sh
uv run python smoke.py           # a sentence through to a merge, via the CLI
uv run python smoke.py office    # the same thing through the Office
uv run python smoke.py discard   # work it, then throw it away
```

### Built with

Python 3.13, FastAPI, Pydantic, pytest, ruff, uv, and the Claude Code CLI.
