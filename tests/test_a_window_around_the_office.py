"""The desktop bundle, and the two things it must not quietly lose.

`desktop/Drydock.swift` is a wrapper: it finds the installed drydock,
starts `drydock app` on a free port, and shows it in a WKWebView. There
is no second engine in it, and nothing here tests AppKit.

What is worth pinning is what the bundle is allowed to be.

**No App Sandbox.** drydock proves its filesystem boundary by running
`sandbox-exec` itself, and a sandboxed process cannot. An entitlement
added for tidiness would take the boundary with it and nothing would
say so. Measured, once, by running `drydock doctor` from inside a
bundle launched through LaunchServices: the boundary proved, the same
sentence as from a terminal.

**No orphaned server.** Quitting the app stops the child. Force
quitting it does not - `applicationWillTerminate` never runs - and that
left a server holding its port with no window in front of it, every
time. So the child watches its parent as well.
"""

import subprocess
import sys
import time
from pathlib import Path

import pytest

SWIFT = Path("desktop/Drydock.swift")
BUILD = Path("desktop/build.sh")
CLI = Path("src/drydock/cli.py").read_text()


class TestTheBundleIsNotSandboxed:
    def test_there_is_no_app_sandbox_entitlement(self):
        """The whole security story depends on this staying absent."""
        said = BUILD.read_text()
        assert "com.apple.security.app-sandbox" not in said
        assert "--entitlements" not in said

    def test_the_reason_is_written_down_where_somebody_would_add_one(self):
        """A future maintainer adding an entitlement should hit the
        paragraph saying why not before they hit the plist."""
        for said in (SWIFT.read_text(), BUILD.read_text()):
            assert "sandbox-exec" in said
            assert "App Sandbox" in said

    def test_it_does_not_freeze_the_engine_into_a_binary(self):
        """The bundle carries drydock as installed packages, not as
        something a freezer rewrote. PyInstaller and py2app both rebuild
        imports and data files their own way, and drydock reads its
        skills and its static assets off disk."""
        said = SWIFT.read_text() + BUILD.read_text()
        assert "PyInstaller" not in said
        assert "py2app" not in said
        assert "uv pip install" in BUILD.read_text()


class TestTheServerGoesWhenTheAppDoes:
    def test_the_app_stops_it_on_the_way_out(self):
        said = SWIFT.read_text()
        assert "func applicationWillTerminate" in said
        assert "backend.stop()" in said

    def test_and_the_server_watches_the_app_as_well(self):
        """The half that covers a force quit, when the line above never
        runs."""
        assert "--quit-with" in SWIFT.read_text()
        assert "def _watch_parent" in CLI
        assert "os.kill(pid, 0)" in CLI

    def test_the_flag_exists_on_the_command_line(self):
        """Through argparse itself rather than by reading the source, so
        a flag that is declared but never reaches the parser fails."""
        done = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys; from drydock.cli import main;"
                    " sys.argv = ['drydock', 'app', '--help']; main()"
                ),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert "--quit-with" in done.stdout + done.stderr

    @pytest.mark.skipif(sys.platform != "darwin", reason="process behaviour, macOS")
    def test_a_child_told_to_watch_a_dead_parent_ends(self, tmp_path):
        """The behaviour itself, with a stand-in parent rather than the
        bundle: a process watching a pid that does not exist should not
        be running a second later."""
        from drydock import cli

        probe = tmp_path / "probe.py"
        probe.write_text(
            "import sys, time\n"
            "sys.path.insert(0, 'src')\n"
            "from drydock.cli import _watch_parent\n"
            # 2**31-1 is a pid nothing has.
            "_watch_parent(2147483646)\n"
            "time.sleep(30)\n"
        )
        assert "_watch_parent" in cli.__dict__ or hasattr(cli, "_watch_parent")
        run = subprocess.Popen(
            [sys.executable, str(probe)],
            cwd=Path.cwd(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(40):
                if run.poll() is not None:
                    break
                time.sleep(0.25)
            assert run.poll() is not None, "it kept running with no parent to serve"
        finally:
            if run.poll() is None:
                run.kill()


class TestItSaysWhatItCannotDo:
    def test_the_build_script_says_the_signature_is_ad_hoc(self):
        """Ad-hoc is enough for the machine that built it and is not
        enough to hand to anybody else. Saying so in the output is the
        difference between a limitation and a surprise."""
        said = BUILD.read_text()
        assert "ad-hoc" in said.lower()
        assert "Developer ID" in said
        assert "notaris" in said.lower() or "notariz" in said.lower()

    def test_a_missing_drydock_is_a_screen_and_not_a_crash(self):
        said = SWIFT.read_text()
        assert "drydock is not installed yet" in said
        assert "uv tool install" in said


class TestTheBundleCarriesItsOwnRuntime:
    """What makes it something to hand to somebody rather than something
    that only works where drydock is already installed."""

    def test_it_bundles_a_python_that_can_be_moved(self):
        """python-build-standalone, because a Homebrew or system Python
        has its prefix compiled in and stops working the moment the
        bundle is dragged anywhere."""
        said = BUILD.read_text()
        assert "uv python install 3.13" in said
        assert "--install-dir" in said
        assert "standalone" in said.lower()

    def test_it_installs_to_a_plain_directory_and_not_a_venv(self):
        """Measured: a virtual environment inside a bundle works until
        the bundle moves. Its `bin/python` is an absolute symlink and its
        console scripts carry absolute shebangs, and both break on the
        first copy. A directory on PYTHONPATH has no path in it."""
        said = BUILD.read_text()
        assert "--target" in said
        assert "uv venv" not in said

    def test_nothing_in_the_bundle_is_started_through_a_shebang(self):
        """Which is the same reason stated in the other direction: the
        interpreter is invoked by path and handed a plain file."""
        said = SWIFT.read_text()
        assert "launch.py" in said
        assert "PYTHONPATH" in said
        assert Path("desktop/launch.py").read_text().count("#!") == 0

    def test_the_bundled_runtime_is_preferred_over_an_installed_one(self):
        """A self-contained build should not quietly run somebody's
        checkout because it happens to be on PATH."""
        said = SWIFT.read_text()
        assert "Backend.bundled()?.python ?? Backend.find()" in said

    def test_the_thin_build_still_exists(self):
        """The window alone, against an installed drydock - which is what
        you want while working on drydock itself, because it picks up the
        checkout instead of a copy frozen at build time."""
        said = BUILD.read_text()
        assert "--thin" in said
        assert "Backend.find()" in SWIFT.read_text()

    def test_claude_code_is_not_bundled_and_the_reason_is_given(self):
        """It has its own installer, its own updater and its own login. A
        copy inside here would be a second one to sign in to."""
        said = BUILD.read_text()
        assert "NOT bundled" in said
        assert "Claude Code" in said
