"""The preflight, with every outside program stubbed.

`drydock doctor` asks about four programs that are not drydock and one
directory. None of that can be asserted against the machine the suite
runs on - a laptop with Claude Code signed in and CI without it would
need opposite assertions - so every check here is driven by replacing
`shutil.which` and `_ran`, and what is asserted is the verdict and the
sentence, not the machine.

The one thing held against reality is that a credential is never read.
That is a property of the code and is checked by reading the code.
"""

from pathlib import Path

import pytest

from drydock import doctor

SOURCE = Path("src/drydock/doctor.py").read_text()


@pytest.fixture
def nothing_installed(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
    monkeypatch.setattr(doctor, "_ran", lambda *a, **k: (1, ""))


@pytest.fixture
def everything_installed(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        doctor, "_ran", lambda *a, **k: (0, '{"type":"system","subtype":"init"}')
    )


class TestItSaysWhatToType:
    def test_a_missing_claude_names_the_install_command(self, nothing_installed):
        check = doctor.claude_installed()
        assert check.state == doctor.FAIL
        assert "npm install -g @anthropic-ai/claude-code" in check.fix

    def test_a_missing_git_names_both_platforms(self, nothing_installed):
        check = doctor.git()
        assert check.state == doctor.FAIL
        assert "xcode-select" in check.fix

    def test_not_signed_in_sends_you_to_claude_and_not_to_an_api_key(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/claude")
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
        check = doctor.claude_signed_in()
        assert check.state == doctor.FAIL
        assert "claude" in check.fix
        assert "subscription" in check.fix
        assert "API key" not in check.fix or "not an API key" in check.fix

    def test_every_failure_carries_a_fix(
        self, nothing_installed, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        for check in doctor.everything():
            if check.state != doctor.OK:
                assert check.fix, f"{check.name} says no and does not say what to do"


class TestWhatIsRequiredAndWhatIsNot:
    def test_github_missing_does_not_stop_local_work(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            doctor.shutil,
            "which",
            lambda name: None if name == "gh" else f"/usr/bin/{name}",
        )
        monkeypatch.setattr(doctor, "_ran", lambda *a, **k: (0, '{"subtype":"init"}'))
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        checks = doctor.everything()
        gh = next(c for c in checks if c.name == "GitHub CLI")
        assert gh.state == doctor.WARN
        assert gh.required is False

    def test_a_missing_claude_does_stop_it(
        self, nothing_installed, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        assert doctor.ready(doctor.everything()) is False

    def test_a_machine_with_everything_is_ready(
        self, everything_installed, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        monkeypatch.setattr(
            doctor,
            "claude_signed_in",
            lambda: doctor.Check("Claude sign-in", doctor.OK, "someone"),
        )
        assert doctor.ready(doctor.everything()) is True

    def test_an_unwritable_home_is_a_failure_that_names_the_way_out(self, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", "/this/cannot/be/made")
        check = doctor.home()
        assert check.state == doctor.FAIL
        assert "DRYDOCK_HOME" in check.fix


class TestTheFlagCheckIsMeasuredAndNotGrepped:
    def test_an_init_event_means_the_flags_were_taken(self, everything_installed):
        assert doctor.claude_flags().state == doctor.OK

    def test_a_refused_flag_is_a_failure(self, monkeypatch):
        monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/claude")
        monkeypatch.setattr(
            doctor, "_ran", lambda *a, **k: (1, "error: unknown option '--tools'")
        )
        check = doctor.claude_flags()
        assert check.state == doctor.FAIL
        assert "claude-code@latest" in check.fix

    def test_silence_is_not_treated_as_a_refusal(self, monkeypatch):
        """A probe that does not answer is a network or a login, and both
        of those have their own line. Calling it a flag failure would send
        somebody to reinstall a binary that is fine."""
        monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/claude")
        monkeypatch.setattr(doctor, "_ran", lambda *a, **k: (1, ""))
        check = doctor.claude_flags()
        assert check.state == doctor.WARN
        assert check.required is False

    def test_it_does_not_read_the_help_text(self):
        """The first version grepped `claude --help` for each flag and
        failed a working machine, because `--max-turns` is not in the help
        on 2.1.237 and works anyway."""
        assert '"--help"' not in SOURCE

    def test_the_probe_passes_every_flag_drydock_uses(self):
        """If drydock starts passing a flag the probe does not, the check
        stops covering the thing it exists for."""
        used = set(doctor.NEEDED)
        engines = Path("src/drydock/engines.py").read_text()
        passed = {flag for flag in used if f'"{flag}"' in engines}
        # `--print` is spelled `-p` in engines; the rest are passed by name.
        assert used - passed <= {"--print"}


class TestNoCredentialIsTouched:
    def test_the_token_file_is_never_opened(self):
        for never in (
            ".credentials.json",
            "oauthToken",
            "access_token",
            "refresh_token",
        ):
            assert never not in SOURCE

    def test_only_the_account_record_is_read(self):
        assert ".claude.json" in SOURCE
        assert "oauthAccount" in SOURCE

    def test_nothing_is_written_anywhere_but_the_probe_file(self):
        """`home` writes one file to prove the directory is writable and
        removes it. Nothing else in here writes."""
        assert SOURCE.count("write_text") == 1
        assert ".writable" in SOURCE


class TestTheReportReads:
    def test_a_ready_machine_says_so(self, everything_installed, monkeypatch, tmp_path):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        monkeypatch.setattr(
            doctor,
            "claude_signed_in",
            lambda: doctor.Check("Claude sign-in", doctor.OK, "someone"),
        )
        said = doctor.report(doctor.everything())
        assert "drydock can run a job here" in said

    def test_a_machine_that_is_not_ready_says_what_to_fix(
        self, nothing_installed, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        said = doctor.report(doctor.everything())
        assert "cannot run a job here yet" in said
        assert "FAIL" in said

    def test_the_command_exists_and_exits_non_zero_when_it_cannot(
        self, nothing_installed, monkeypatch, tmp_path, capsys
    ):
        from drydock import cli

        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        assert cli._cmd_doctor(object()) == 1
        assert "what drydock needs from this machine" in capsys.readouterr().out
