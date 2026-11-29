"""The few choices that are not per-project.

One of them decides whether finished work leaves the machine. It used to
be on by default and is off now: a push cannot be undone from in here,
and nothing should leave a machine because nobody said not to. So what
is pinned hardest is that an unreadable file falls back to the default
rather than to nothing - and that the default is the local one.
"""

from drydock.settings import Settings


class TestTheDefault:
    def test_nothing_leaves_the_machine_unless_somebody_asks(self, tmp_path):
        """A push is the one thing in here that cannot be undone from
        here. A draft pull request on somebody else's repository has
        been seen by the time anybody regrets it."""
        assert Settings().publish_when_done is False


class TestItSurvivesBeingClosed:
    def test_a_choice_is_written_and_read_back(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        Settings(publish_when_done=False).save()
        assert Settings.load().publish_when_done is False

    def test_nothing_saved_yet_is_the_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "never-written"))
        assert Settings.load().publish_when_done is False

    def test_a_file_that_cannot_be_read_is_the_default(self, tmp_path, monkeypatch):
        """And the default is the safe one, which is what makes an
        unreadable file something to recover from rather than a decision
        to publish."""
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        (tmp_path / "settings.json").write_text("{ not json")
        assert Settings.load().publish_when_done is False

    def test_somebody_who_turned_it_on_keeps_it_on(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        (tmp_path / "settings.json").write_text('{"publish_when_done": true}')
        assert Settings.load().publish_when_done is True

    def test_a_setting_that_no_longer_exists_is_ignored(self, tmp_path, monkeypatch):
        """An older file must not stop the program from starting."""
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        (tmp_path / "settings.json").write_text(
            '{"publish_when_done": false, "a_setting_that_was_removed": 3}'
        )
        assert Settings.load().publish_when_done is False
