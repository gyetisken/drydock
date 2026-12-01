"""First-time setup, and the one thing it must never do.

Setup is the same questions `doctor` asks with somebody in front of
them. What is worth pinning is not the wording but the boundaries:

  - it never holds a credential, and never writes one down
  - it never installs anything on somebody's machine unasked
  - it does not mark itself finished over a machine that is not ready
  - the command line and the office read the same answer, so they
    cannot disagree about whether this machine is set up

The logins themselves are Claude Code's and GitHub's own flows, started
and then waited for. Nothing here tests those: they belong to those
programs, and a test that stubbed them would only be testing the stub.
"""

from pathlib import Path

import pytest

from drydock import doctor, setup
from drydock.settings import Settings

SOURCE = Path("src/drydock/setup.py").read_text()
WEB = Path("src/drydock/web.py").read_text()
JS = Path("src/drydock/static/chat.js").read_text()


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
    monkeypatch.delenv("DRYDOCK_SKIP_SETUP", raising=False)
    return tmp_path


@pytest.fixture
def ready(monkeypatch):
    """A machine where everything required answers yes."""
    monkeypatch.setattr(
        doctor,
        "everything",
        lambda: [
            doctor.Check("Claude Code", doctor.OK, "there"),
            doctor.Check("Claude sign-in", doctor.OK, "someone"),
            doctor.Check("GitHub CLI", doctor.WARN, "not installed", required=False),
        ],
    )


class TestItIsAskedOnceAndRemembered:
    def test_a_machine_nobody_has_set_up_wants_setup(self, fresh):
        assert setup.wanted() is True

    def test_finishing_is_remembered(self, fresh, ready):
        assert setup.finish()["ok"] is True
        assert setup.wanted() is False

    def test_it_is_remembered_by_version_rather_than_a_flag(self, fresh, ready):
        """So a release that adds a step can ask for that step without
        asking for all of them again."""
        setup.finish()
        assert Settings.load().setup_done == setup.VERSION

        # A later drydock that added a step.
        import drydock.setup as module

        was = module.VERSION
        try:
            module.VERSION = was + "x"
            assert setup.wanted() is True
        finally:
            module.VERSION = was

    def test_an_escape_hatch_exists_for_scripts(self, fresh, monkeypatch):
        monkeypatch.setenv("DRYDOCK_SKIP_SETUP", "1")
        assert setup.wanted() is False


class TestItWillNotMarkItselfDone:
    def test_a_machine_that_is_not_ready_cannot_finish(self, fresh, monkeypatch):
        monkeypatch.setattr(
            doctor,
            "everything",
            lambda: [
                doctor.Check("Claude Code", doctor.FAIL, "not on PATH", "install it")
            ],
        )
        out = setup.finish()
        assert out["ok"] is False
        assert setup.wanted() is True

    def test_the_office_endpoint_re_checks_rather_than_believing_the_page(self):
        """The screen posts "I am done". The server asks the machine."""
        assert "def setup_finish" in WEB
        assert "setup.finish(body.project)" in WEB
        assert "doctor.ready(checks)" in SOURCE


class TestNoCredentialAndNoInstalling:
    def test_setup_writes_nothing_but_settings(self):
        """The only thing it persists goes through `Settings.save`, which
        is a dataclass of named non-secret fields. No file is opened for
        writing anywhere in here, so there is nowhere for a credential to
        land even by accident."""
        assert "write_text" not in SOURCE
        assert "open(" not in SOURCE
        assert SOURCE.count("kept.save()") >= 1

    def test_the_settings_file_holds_no_secret(self, fresh, ready):
        setup.finish()
        import json

        kept = json.loads((fresh / "settings.json").read_text())
        for key in kept:
            assert "token" not in key.lower()
            assert "secret" not in key.lower()
            assert "key" not in key.lower()

    def test_it_does_not_implement_an_oauth_flow(self):
        """Claude Code has one. Building a second one, or capturing what
        comes back from theirs, is the line this must not cross."""
        for never in ("oauth2", "authorize?", "client_secret", "code_verifier"):
            assert never not in SOURCE.lower()

    def test_the_claude_login_is_claude_code_s_own_command(self):
        assert '_run_in_front(["claude"])' in SOURCE

    def test_the_github_login_is_gh_s_own_command(self):
        assert '_run_in_front(["gh", "auth", "login"])' in SOURCE

    def test_it_installs_nothing(self):
        """It prints the line to paste. Running a package manager on
        somebody's machine unasked is a different kind of program."""
        for never in ("npm install", "brew install", "pip install"):
            assert f'_run_in_front(["{never.split()[0]}"' not in SOURCE
        assert "Install these first" in SOURCE


class TestBothFrontDoorsAgree:
    def test_the_office_reads_the_same_state_the_cli_does(self):
        assert "setup.state()" in WEB

    def test_the_office_has_a_first_run_screen(self):
        assert 'id="firstrun"' in WEB
        assert "async function firstRun()" in JS
        assert '"/api/setup"' in JS

    def test_the_screen_offers_the_logins_rather_than_asking_for_a_token(self):
        assert 'data-login="claude"' in JS
        assert 'data-login="github"' in JS
        assert "password" not in JS.lower()

    def test_skipping_does_not_count_as_finishing(self):
        """A skipped screen comes back next time, because the machine is
        still not ready."""
        assert 'firstrun-skip").onclick' in JS
        assert "firstrun-skip" in JS
        skip = JS[JS.index('$("firstrun-skip").onclick') :][:200]
        assert "/api/setup/finish" not in skip

    def test_github_is_optional_in_both(self):
        assert "optional" in SOURCE.lower()
        assert "optional" in JS[JS.index("async function firstRun") :][:3000].lower()


class TestTheStateItHandsTheOffice:
    def test_it_carries_the_checks_and_whether_setup_is_needed(self, fresh, ready):
        said = setup.state()
        assert set(said) >= {"needed", "ready", "version", "checks", "last_project"}
        assert said["checks"]
        for check in said["checks"]:
            assert set(check) == {"name", "state", "said", "fix", "required"}

    def test_a_chosen_project_is_remembered(self, fresh, ready, tmp_path):
        project = tmp_path / "work"
        project.mkdir()
        setup.finish(str(project))
        assert Settings.load().last_project == str(project)

    def test_a_project_that_is_not_there_is_not_remembered(self, fresh, ready):
        setup.finish("/nowhere/at/all")
        assert Settings.load().last_project == ""
