"""Closing the network around the engineer, on macOS, when asked.

Off unless `DRYDOCK_NETJAIL=1`. Nothing here runs otherwise.

The reason it exists is a thing that was demonstrated rather than
argued: the fence around a worker is a list of command names, and a list
of command names is not a network boundary. An engineer writes a test
file, the verifier runs the project's own test command, the file opens a
socket. No refused command appears anywhere in that, because none is
used. Measured: a `node --test` file resolving a public address under
the existing fence, with every network command still absent from the
allow-list.

So this closes it one level down, where the operating system can be made
to care. The engineer's worker, and every process it starts, runs under
a seatbelt profile that denies outbound connections - except to one port
on loopback, where a proxy accepts CONNECT to two short lists and
refuses everything else:

  REGISTRIES     where the project's dependencies come from.
  CONTROL_PLANE  `api.anthropic.com`, which is the worker's own
                 connection. It is a Claude Code process; without this
                 it cannot think, the way this program cannot publish
                 without `git push`. Kept as a separate list so a
                 refusal can say which question it is answering, and as
                 an exact host so no subdomain rides in on it.

That second list was missing for the whole life of this module and
nobody noticed, because every compatibility test was build, test,
preview and fetch - none of which needs a model. The first real jailed
worker came back `Failed to authenticate. API Error: 403
api.anthropic.com is not a package registry this run may reach` and the
run reported every item BLOCKED.

WHAT THIS IS NOT, and the word "isolation" is wrong for it:

  DNS still leaves.  macOS resolves names through mDNSResponder over a
                     path `network-outbound` does not mediate, and
                     denying every `mach-lookup` does not stop it
                     either - both tried, both measured. A worker can
                     put data in a hostname label and the lookup carries
                     it off the machine. Slow, noisy, loggable, open.
  Registries are a   The proxy tunnels TLS to npmjs and the rest. What
  channel.           travels inside that tunnel is not visible to it. A
                     worker could publish a package, or put bytes in a
                     request path.
  seatbelt is        Apple deprecated `sandbox-exec`. It works today.
  deprecated.        Nothing promises it works next release.

And the compatibility cost it used to have, and how it was paid:
`drydock-look` could not work in here. It starts the project's dev server
and then connects to it, and that connection is loopback-to-loopback,
which this profile denies along with everything else. Narrowing the
allowance to just that port was tried and cannot be written: seatbelt
takes an exact port or a wildcard - no range, no pattern - the profile
is fixed when the worker execs while the port is chosen inside the jail
minutes later, nothing inside can widen it (a nested profile is refused
outright, not merely ignored), and there is no filter for whose process
is listening, so an allowed port would trust a leftover server from an
unrelated run. All four were measured. See
`TestWhySpecificLocalPortsCannotBeAllowed`.

So the port was not opened and the work moved instead, following
`drydock-web`: drydock holds the socket, the worker asks. The profile
names a second loopback port - the errand desk - and both it and the
proxy are sockets this process bound before writing the profile, which
is how "whose port is it" gets answered without a filter for it.

What crosses is a token and some routes. Which repository, which command
starts it, where the pictures go and how many looks are left were all
decided here when the token was issued; a worker that lies about any of
them is describing something this side never reads. The routes are
checked on both sides, because a check that only runs where the caller
runs is not a check. The token dies with the item.

The desk takes two verbs and answers in text, and that is the whole of
its surface. It is not a proxy and not a shell.

  LOOK <token> <routes>   start this project, photograph these pages
  WEB  <token> <find|get|read> ...
                          one of `drydock-web`'s own operations

The second one is there because `drydock-web` could not work in the jail
either, for a different reason than looking: the proxy tunnels package
registries, and Wikimedia is not a registry. Adding it to that list was
the smaller change and the wrong one - the list is the blast radius, and
a tunnel to a picture host is still a tunnel. So fetching moved out the
same way looking did.

What crosses is a named operation, never an address this side chose and
never a command. The desk re-checks the shape and then runs
`drydock-web`'s own `main`, so the https-only rule, the per-address SSRF
check, the size caps, the licence recording and the fetch tally are the
ones that were already there rather than a second copy of them living
out here. Measured: with the jail on, all four verbs answer exactly what
they answer with it off, a `read` of 169.254.169.254 or 127.0.0.1 is
refused, and a worker's own socket to `commons.wikimedia.org` is EPERM.

Each verb gets its own token. A token issued for looking cannot be spent
on fetching, nothing in a refusal says which part was wrong, and both
die when the item does.

WHERE THE ENGINEER'S CODE RUNS, which is more places than the engineer:

The jail first went around one worker, and that was not the boundary.
The repository's build command, its test command and its dev server are
the engineer's code under other names, and four stations run them:

  engineer      the worker itself                        jailed
  verifier      the build preflight, the build, the      jailed
                suite - it runs the files the engineer
                just wrote
  analyst       the baseline build and suite, before     jailed
                any work
  preview       `npm run dev`, for as long as the         jailed
                looking takes

Measured before they were: with the jail on, an engineer wrote a test
file that opened a socket and the verifier's `npm test` carried the
connection through. The engineer's own shell was shut at the time.

They are marked at one place - `shell.run(untrusted=True)` - and asked
for rather than assumed, because the callers that must not have it run
through the same function: `git fetch`, `git push` and the rest are
drydock's own commands, and a jail there would take the network from the
only part of the program that needs it.

WHAT IS STILL OUTSIDE, named rather than implied:

  `drydock-web    `read` fetches a public page by GET. That is its
  read`.          interface and it is unchanged, which also means a URL
                  can carry bytes outward in its path or query. Same
                  shape as the registry tunnels: watched, logged,
                  capped, and not closed.
  the browser.    Chrome renders the page, which means it runs the
                  repository's JavaScript with an ordinary network. It
                  is launched by this process, deliberately outside -
                  a headless browser that cannot reach the network
                  cannot load a font or a picture, and the point of
                  looking is to see what a visitor sees. What it is
                  given is a loopback URL and a profile directory; what
                  it reads back is a screenshot and a count.
  toolchain       `detect.installed` runs `node --version` and four
  probes.         like it, before any work exists. Fixed command names
                  from this program, not from the repository.
  everything      Off by default. With `DRYDOCK_NETJAIL` unset none of
  when it is      this applies and the stations run as they always did.
  off.

What it does buy: the demonstrated path is closed, every allowed
connection is named in a log, and anything else fails loudly rather than
succeeding quietly.

It never degrades. A jail that cannot be built raises; it does not hand
back an unjailed command and let a run believe it was confined. That
failure mode - the guard that silently is not there - is worse than no
guard, because somebody then trusts it.
"""

import contextlib
import ipaddress
import os
import platform
import secrets
import select
import shutil
import socket
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

FLAG = "DRYDOCK_NETJAIL"

# The hosts a build genuinely needs. Suffix-matched on a label boundary,
# so `.npmjs.org` matches `registry.npmjs.org` and not `evil-npmjs.org`.
# Short on purpose: every entry is somewhere bytes could be put, and the
# list is the blast radius.
REGISTRIES = (
    ".npmjs.org",
    ".yarnpkg.com",
    "pypi.org",
    ".pythonhosted.org",
    ".golang.org",
    ".crates.io",
    ".maven.apache.org",
    ".nuget.org",
)

# Where a toolchain keeps what it downloaded. Read and written freely,
# because a build that cannot reach its own cache is a build that fails
# for a reason nobody will connect to a sandbox. None of these holds
# anything of the person's that the worker does not already need.
TOOLCHAIN = (
    ".cache",
    ".drydock",
    "Library/Caches",
    "Library/Application Support/uv",
    ".local/share/uv",
    ".local/share/virtualenvs",
    ".npm",
    ".bun",
    ".deno",
    ".cargo",
    ".rustup",
    ".m2",
    ".gradle",
    ".nuget",
    ".dotnet",
    ".gem",
    ".bundle",
    ".composer",
    ".pyenv",
    ".nvm",
    ".sdkman",
    "go/pkg",
)

# Read, not written. Git refuses to run without the first one.
READ_ONLY = (
    ".gitconfig",
    ".gitignore_global",
    ".config/git",
)


def _confinement(inside: Path) -> str:
    """The rules that keep a worker's own code inside one directory.

    The command filter cannot do this. It reads command names and the
    paths spelt beside them, and a program is neither: `python -c
    "open(...)"` and a script the worker wrote itself both carry their
    paths inside a program the filter never parses. Measured, not
    assumed - six spellings read a file outside the project before this
    existed, and the sixth was a file the worker wrote in the repository
    and ran with the project's own interpreter, which no list of command
    names can tell apart from the work.

    So the boundary moves to the kernel, where a path is a path whoever
    spelt it.

    Scoped to the person's home directory rather than the whole disk.
    `/etc` and `/usr` hold no secret of theirs and denying them stops
    every process from starting - a profile that denies `file-read*`
    outright aborts `/bin/echo`, because the loader reads too. What is
    worth keeping out of an agent's reach is under `~`: keys, other
    people's projects, this program's own state, the browser's
    cookies. That is what this closes.
    """
    home = Path.home()
    allowed = [inside.resolve(), *(home / part for part in TOOLCHAIN)]
    # This program's own interpreter, when it lives under the home
    # directory. `~/.drydock/bin` holds two-line scripts that exec it,
    # and a script whose interpreter cannot be read is a command that
    # answers `Operation not permitted`. The same gap was measured in
    # Claude Code's sandbox - see `engines._our_own_tools`.
    from .engines import _our_own_tools

    allowed += [Path(p) for p in _our_own_tools()]
    read_only = [home / part for part in READ_ONLY]
    lines = [
        ";; The worker's own code may read and write one directory. Not",
        ";; the command filter's job: see _confinement().",
        f'(deny file-read* (subpath "{home}"))',
        f'(deny file-write* (subpath "{home}"))',
        ";; Resolving a path walks every directory above it, so the names",
        ";; have to be readable even where the contents are not.",
        f'(allow file-read-metadata (subpath "{home}"))',
        "(allow file-read* file-write*",
        *(f'    (subpath "{where}")' for where in allowed),
        ")",
        "(allow file-read*",
        *(f'    (literal "{where}") (subpath "{where}")' for where in read_only),
        ")",
    ]
    return "\n".join(lines)


PROFILE = """(version 1)
(allow default)

;; Everything outbound is closed. The engineer's own code runs under
;; this, which is the point: a list of command names never saw the test
;; file that opened a socket.
(deny network-outbound)
(deny network-inbound)

;; Two ways out, both to sockets this process bound itself before the
;; profile was written - so "whose port is it" is answered by having
;; opened it, which is the one way seatbelt cannot answer. The first is
;; the dependency proxy. The second is where `drydock-look` sends its
;; request, because the looking happens out here where there is a
;; loopback to use.
(allow network-outbound (remote ip "localhost:{port}"))
(allow network-outbound (remote ip "localhost:{errand}"))

;; Not the network, and some toolchains need them.
(allow network-outbound (remote unix-socket))
(allow network-inbound (local ip "localhost:*"))

{confine}
"""


class CannotJail(RuntimeError):
    """The jail could not be built, so the run must not pretend it was."""


def wanted() -> bool:
    return os.environ.get(FLAG, "") == "1"


# --------------------------------------------------------------------------
# The proxy
# --------------------------------------------------------------------------


# The worker's own control plane, kept apart from the registries on
# purpose. The worker *is* a Claude Code process: it cannot think without
# reaching this, the way this program cannot publish without `git push`.
#
# Measured, and the reason this exists: with only the registries allowed,
# the engineer came back `Failed to authenticate. API Error: 403
# api.anthropic.com is not a package registry this run may reach`, and
# every item was reported BLOCKED. Netjail had never run a real worker -
# every compatibility test until then was build, test, preview and fetch,
# none of which needs a model.
#
# Exact host, no leading dot, so no subdomain rides in on it. Port 443
# only, like everything else here.
#
# WHAT IT COSTS, and the word "closed" is wrong for it: this is an
# egress channel and a wide one. Sending the repository to the model is
# what a coding agent does, so anything the worker can read it can also
# put in a request. The jail does not change that and was never able to.
# What it changes is that a worker cannot reach anywhere *else*.
CONTROL_PLANE = ("api.anthropic.com",)


def _matches(host: str, rules) -> bool:
    """The host, or a subdomain of it. Never a name that merely ends in it.

    The first version matched by suffix against the list as written, and
    `pypi.org` is in it without a leading dot - so `notpypi.org` ends
    with `pypi.org` and was allowed. Caught by its own test before
    anything ran. Every entry is normalised to a bare domain here and
    matched on a label boundary, so the list cannot be made unsafe by
    how somebody spells an entry in it.
    """
    host = host.lower().rstrip(".")
    if not host:
        return False
    for rule in rules:
        bare = rule.lower().strip().lstrip(".")
        if host == bare or host.endswith("." + bare):
            return True
    return False


def reachable(host: str) -> str:
    """Which list lets this host through, or "" for none.

    Two lists rather than one longer list, because they answer different
    questions and a refusal should say which one it is. A registry is
    where the project's dependencies come from; the control plane is how
    the worker exists at all.
    """
    if _matches(host, CONTROL_PLANE):
        return "control plane"
    if _matches(host, REGISTRIES):
        return "registry"
    return ""


def _permitted(host: str) -> bool:
    """Kept for the registry question alone, which is what it always was."""
    return _matches(host, REGISTRIES)


def _public(host: str) -> tuple[bool, str]:
    """Resolve here, and refuse anything landing off the open internet.

    Here rather than in the worker: the jail has no resolver it may use,
    so a name is only ever turned into an address on this side, by code
    that then checks what it got.
    """
    try:
        found = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError) as exc:
        return False, f"{host} does not resolve ({exc})"
    for info in found:
        where = info[4][0]
        ip = ipaddress.ip_address(where)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False, f"{host} resolves to {where}, which is not public"
    return True, found[0][4][0]


REFUSAL = (
    "{why}\n\n"
    "This run has the network closed except for package registries. If "
    "the item needs something else from the internet, say so in your "
    "report rather than working around it.\n"
)


class _Through(socketserver.BaseRequestHandler):
    """CONNECT to a registry, on 443, and nothing else.

    Deliberately not a forward proxy: a plain GET would make this an
    open relay for anything that speaks HTTP. Deliberately not
    port-agnostic: CONNECT to 22 is how a proxy becomes an SSH tunnel.
    """

    def handle(self) -> None:
        sock = self.request
        sock.settimeout(20)
        try:
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 8192:
                chunk = sock.recv(1024)
                if not chunk:
                    return
                head += chunk
        except OSError:
            return

        parts = head.split(b"\r\n", 1)[0].decode("latin-1").split()
        if len(parts) < 2:
            return self._no(sock, 400, "that is not a request this understands")
        method, target = parts[0].upper(), parts[1]

        if method != "CONNECT":
            self.server.noted.append(("refused", f"{method} {target[:60]}"))
            return self._no(
                sock,
                403,
                f"{method} is not forwarded. This tunnels CONNECT to a "
                "package registry and is not a general web proxy.",
            )
        host, _, port = target.rpartition(":")
        host = host.strip("[]")
        if port != "443":
            self.server.noted.append(("refused", f"CONNECT {target} (port)"))
            return self._no(
                sock, 403, f"port {port or '?'} is not open from here. Only 443."
            )
        why = reachable(host)
        if not why:
            self.server.noted.append(("refused", f"CONNECT {target} (host)"))
            return self._no(
                sock,
                403,
                f"{host} is not somewhere this run may reach. Package "
                f"registries: {', '.join(REGISTRIES)}. Nothing else, except "
                f"the model API itself ({', '.join(CONTROL_PLANE)}), which is "
                "this worker's own connection and not a way out to anywhere.",
            )
        ok, where = _public(host)
        if not ok:
            self.server.noted.append(("refused", f"CONNECT {target} ({where})"))
            return self._no(sock, 403, where)

        try:
            out = socket.create_connection((where, 443), timeout=20)
        except OSError as exc:
            self.server.noted.append(("failed", f"{host}: {exc}"))
            return self._no(sock, 502, f"{host} did not answer: {exc}")

        self.server.noted.append(("allowed", f"CONNECT {host}:443 -> {where} ({why})"))
        sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        self._pipe(sock, out)

    @staticmethod
    def _no(sock, code: int, why: str) -> None:
        body = REFUSAL.format(why=why).encode()
        with contextlib.suppress(OSError):
            sock.sendall(
                b"HTTP/1.1 %d Forbidden\r\nContent-Type: text/plain\r\n"
                b"Content-Length: %d\r\nConnection: close\r\n\r\n%s"
                % (code, len(body), body)
            )

    @staticmethod
    def _pipe(a, b) -> None:
        a.settimeout(None)
        b.settimeout(None)
        try:
            while True:
                ready, _, _ = select.select([a, b], [], [], 180)
                if not ready:
                    return
                for who in ready:
                    data = who.recv(65536)
                    if not data:
                        return
                    (b if who is a else a).sendall(data)
        except OSError:
            return
        finally:
            for s in (a, b):
                with contextlib.suppress(OSError):
                    s.close()


class _Proxy(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    noted: list


_RUNNING: _Proxy | None = None
_LOCK = threading.Lock()


def proxy() -> _Proxy:
    """The one dependency proxy for this process, started on first use.

    Loopback only. A proxy on 0.0.0.0 is a proxy for the local network,
    and the jail is the only thing that should be able to reach it.
    """
    global _RUNNING
    with _LOCK:
        if _RUNNING is None:
            server = _Proxy(("127.0.0.1", 0), _Through)
            server.noted = []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            _RUNNING = server
        return _RUNNING


def allowed_so_far() -> list:
    """What the proxy has been asked for. For the record and the report."""
    return list(proxy().noted) if _RUNNING is not None else []


# --------------------------------------------------------------------------
# The jail
# --------------------------------------------------------------------------


def possible() -> str:
    """Empty if a jail can be built here, otherwise why it cannot."""
    if platform.system() != "Darwin":
        return (
            f"{FLAG}=1 was set and this is {platform.system()}, not macOS. "
            "This prototype is seatbelt and nothing else; there is no "
            "Linux implementation yet."
        )
    if not shutil.which("sandbox-exec"):
        return f"{FLAG}=1 was set and `sandbox-exec` is not on this machine."
    return ""


# --------------------------------------------------------------------------
# The errand desk
# --------------------------------------------------------------------------


# token -> (verb, what it may ask for). The verb is kept beside the
# closure rather than inferred from the request, so a token issued for
# looking cannot be spent on fetching and the other way round. Two
# tokens, two authorities, one desk.
ERRANDS: dict[str, tuple[str, object]] = {}
_DESK: socketserver.ThreadingTCPServer | None = None
_DESK_LOCK = threading.Lock()


class _Errand(socketserver.BaseRequestHandler):
    """One request, one verb, and the worker names no path and no command.

    It sends a token and some routes. What repository that token belongs
    to, where the pictures go and what command starts the project are all
    decided here, from what was written down when the token was issued.
    A worker that lies about any of it is describing something this side
    never reads.
    """

    def handle(self) -> None:
        sock = self.request
        sock.settimeout(600)
        try:
            said = b""
            while b"\n" not in said and len(said) < 4096:
                chunk = sock.recv(512)
                if not chunk:
                    return
                said += chunk
        except OSError:
            return
        answer = self._answer(said.split(b"\n", 1)[0].decode("utf-8", "replace"))
        with contextlib.suppress(OSError):
            sock.sendall(answer.encode() + b"\n\x00")

    @staticmethod
    def _answer(line: str) -> str:
        parts = line.split()
        if len(parts) < 2 or parts[0] not in VERBS:
            return "NOT LOOKED\n  that is not a request this desk takes"
        verb, token, rest = parts[0], parts[1], parts[2:]
        held = ERRANDS.get(token)
        if held is None or held[0] != verb:
            # Not "wrong token" and not "wrong verb" - a worker that can
            # tell those apart is a worker that can enumerate. Nothing
            # here says which part was wrong.
            return VERBS[verb] + "\n  this request was not recognised"
        refused = _not_asked(verb, rest)
        if refused:
            return refused
        return held[1](rest)


# The two verbs this desk takes, and the heading each refusal wears. A
# worker reads the heading to tell "refused" from "nothing found", so
# the wrong one would be read as an answer.
VERBS = {"LOOK": "NOT LOOKED", "WEB": "NOT FETCHED"}


def _not_asked(verb: str, rest: list[str]) -> str:
    """Re-check what the worker asked for, on this side.

    The worker checked it too. A check that only runs where the caller
    runs is not a check, and this side is the one holding the socket.

    Neither verb takes an address or a command from the worker. LOOK
    takes paths on a project whose directory was decided here; WEB takes
    one of four named operations, and the only addresses it will accept
    are ones `drydock-web` itself would have accepted, checked by
    `drydock-web`'s own code rather than by a copy of it living here.
    """
    from .route import is_route

    if verb == "LOOK":
        for route in rest:
            if not is_route(route):
                return f"NOT LOOKED\n  {route!r} is not a path on this project"
        return ""

    from .outside import not_permitted

    why = not_permitted(rest)
    return f"NOT FETCHED\n  {why}" if why else ""


def desk() -> socketserver.ThreadingTCPServer:
    """The one errand desk for this process, bound on first use."""
    global _DESK
    with _DESK_LOCK:
        if _DESK is None:
            server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Errand)
            server.daemon_threads = True
            server.allow_reuse_address = True
            threading.Thread(target=server.serve_forever, daemon=True).start()
            _DESK = server
        return _DESK


def an_errand(doing, verb: str = "LOOK") -> str:
    """Register one piece of privileged work and return its token.

    The token is the whole of the worker's authority: it names one verb,
    one repository, one item and one budget, it was issued here, and it
    is forgotten when the item is. A second kind of work gets a second
    token rather than a wider one.
    """
    if verb not in VERBS:
        raise ValueError(f"{verb!r} is not a verb this desk takes")
    token = secrets.token_urlsafe(24)
    ERRANDS[token] = (verb, doing)
    return token


def forget(token: str) -> None:
    ERRANDS.pop(token, None)


# What drydock's own process is carrying that a confined worker must not
# inherit. Each of these points at drydock's installation, which is
# outside the directory the worker may read - so a worker that inherits
# them runs an interpreter it cannot open. Found by running the jail and
# watching `python3 -c` fail on drydock's own `pyvenv.cfg`.
BORROWED = ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH")


def _unborrowed(env: dict) -> dict:
    """The environment with drydock's own toolchain taken back out."""
    mine = Path(__file__).resolve().parents[2]
    out = {k: v for k, v in env.items() if k not in BORROWED}
    path = out.get("PATH")
    if path:
        kept = [
            part
            for part in path.split(os.pathsep)
            if part and not Path(part).resolve().is_relative_to(mine)
        ]
        out["PATH"] = os.pathsep.join(kept)
    return out


def around(
    command: list[str], env: dict, inside: Path | None = None
) -> tuple[list[str], dict]:
    """Wrap one command in the jail, and point it at the proxy.

    `inside` is the one directory this command's own code may read and
    write. Without it the jail closes the network and nothing else,
    which is what it did before, and the caller is saying it has no
    directory to name rather than that there is nothing to confine.

    Raises `CannotJail` rather than returning the command unwrapped. A
    guard that quietly is not there is worse than none, because the run
    then reports a confinement it did not have.
    """
    why = possible()
    if why:
        raise CannotJail(why)

    port = proxy().server_address[1]
    errand = desk().server_address[1]
    try:
        where = Path(tempfile.mkdtemp(prefix="drydock-netjail-")) / "profile.sb"
        where.write_text(
            PROFILE.format(
                port=port,
                errand=errand,
                confine=_confinement(inside) if inside else "",
            )
        )
    except OSError as exc:
        raise CannotJail(f"the sandbox profile could not be written: {exc}") from exc

    through = f"http://127.0.0.1:{port}"
    env = _unborrowed(env) if inside else dict(env)
    env = {
        **env,
        # Proxy-aware clients reach the registries. Everything else finds
        # the network closed, which is the whole point.
        "HTTPS_PROXY": through,
        "https_proxy": through,
        "HTTP_PROXY": through,
        "http_proxy": through,
        "npm_config_proxy": through,
        "npm_config_https_proxy": through,
        "NO_PROXY": "",
        # So a worker can see it is in one without being told twice.
        "DRYDOCK_NETJAIL_PORT": str(port),
        # Where to send a look, and where to send a fetch. One desk, one
        # port; what may be asked of it is decided by the token, which is
        # added per item by whoever registered the errand.
        "DRYDOCK_LOOK_VIA": str(errand),
        "DRYDOCK_WEB_VIA": str(errand),
    }
    return ["sandbox-exec", "-f", str(where), *command], env


def said() -> str:
    """One line for the feed, so a jailed run says so out loud.

    It has to name both lists. "Package registries only" was true of the
    profile and false of what is open, which is the kind of sentence
    somebody reads once and then trusts.
    """
    return (
        "the network is closed for the engineer: package registries and the "
        "model API, through a proxy, and nothing else. DNS, the registries "
        "and the model API are all still channels - this is not isolation."
    )


if __name__ == "__main__":  # pragma: no cover - a hand check, not a test
    print(possible() or f"a jail can be built here; proxy on {proxy().server_address}")
    sys.exit(0)
