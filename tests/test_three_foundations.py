"""Three things that were wrong underneath, and the tests that keep them right.

Each was found by using the program rather than reading it: a field the
worker wrote and nothing carried, a sandbox that was opt-in and
therefore usually absent, and a record that could not be found from the
directory somebody happened to be standing in.
"""

import json
import os
import sys
from pathlib import Path

import pytest

from drydock import boundary
from drydock import run as run_module
from drydock.engines import (
    CAN_BE_CONFINED,
    OURS,
    WRITTEN,
    CannotConfine,
    EngineResult,
    _confinement,
    _the_shape,
)


class TestAReportFieldCannotBeLostInTranslation:
    """Twice a field was added to two places out of three and vanished:
    `walled`, then `evidence`. The list is declared once now."""

    def test_the_three_places_name_the_same_fields(self):
        shape = _the_shape()
        held = set(EngineResult.__dataclass_fields__)
        for said in WRITTEN:
            assert f'"{said.name}"' in shape
            assert said.name in held
        for name in OURS:
            assert name in held

    def test_adding_a_field_to_the_list_reaches_the_contract(self):
        """The property that makes the list a source of truth rather
        than a third copy: the sentence is generated from it."""
        from drydock.engines import Said, _the_shape

        extra = Said("whatever", "", str, '""')
        from drydock import engines

        was = engines.WRITTEN
        try:
            engines.WRITTEN = (*was, extra)
            assert '"whatever"' in _the_shape()
        finally:
            engines.WRITTEN = was

    def test_an_old_record_still_loads(self):
        """Backward compatibility, by the only test that matters: a
        record written before any of this is still readable."""
        from drydock.models import ItemResult

        old = {
            "item": {
                "id": 1,
                "title": "t",
                "rationale": "r",
                "files": [],
                "verify_with": "tests",
            },
            "outcome": "done",
        }
        held = ItemResult.model_validate(old)
        assert held.evidence == []
        assert held.walled == ""


class TestTheWorkerIsConfinedByDefault:
    def test_the_settings_carry_a_sandbox(self, tmp_path):
        settings, _ = _confinement(tmp_path)
        held = json.loads(settings)
        assert held["sandbox"]["enabled"] is True

    def test_the_home_directory_is_closed_and_the_repository_is_not(self, tmp_path):
        held = json.loads(_confinement(tmp_path)[0])["sandbox"]["filesystem"]
        assert str(Path.home()) in held["denyRead"]
        assert str(tmp_path.resolve()) in held["allowRead"]
        assert str(tmp_path.resolve()) in held["allowWrite"]

    def test_the_toolchain_caches_are_open(self, tmp_path):
        """A build that cannot reach its own cache fails for a reason
        nobody connects to a sandbox."""
        held = json.loads(_confinement(tmp_path)[0])["sandbox"]["filesystem"]
        for cache in (".cache", "Library/Caches", ".npm", ".cargo"):
            assert str(Path.home() / cache) in held["allowRead"]

    def test_the_hook_is_still_there(self, tmp_path):
        """The kernel is the boundary; the hook still refuses a path
        before the call rather than after, and both are kept."""
        held = json.loads(_confinement(tmp_path)[0])
        assert "hooks" in held
        assert "drydock.confine" in json.dumps(held["hooks"])

    def test_an_unsupported_platform_refuses_rather_than_running_open(
        self, tmp_path, monkeypatch
    ):
        """The whole point. A confinement that is not there is worse
        than none, because the run reports one it did not have."""
        monkeypatch.setattr(sys, "platform", "win32")
        with pytest.raises(CannotConfine) as refused:
            _confinement(tmp_path)
        assert "win32" in str(refused.value)

    @pytest.mark.parametrize("platform", list(CAN_BE_CONFINED))
    def test_the_supported_platforms_do_not_refuse(
        self, tmp_path, monkeypatch, platform
    ):
        """The platform list, which is what this class is about.

        The boundary proof is stubbed rather than run: pretending to be
        macOS on a Linux runner means claiming a `sandbox-exec` that is
        not installed, and the proof correctly refuses that. What it
        does when it refuses, and when it should, is
        `test_the_boundary_is_proven.py`.
        """
        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setattr(
            boundary, "proof", lambda repo: boundary.Proof(True, how="stubbed")
        )
        settings, _ = _confinement(tmp_path)
        assert json.loads(settings)["sandbox"]["enabled"] is True


class TestARecordIsFoundFromAnywhere:
    def test_the_home_is_not_the_current_directory(self):
        assert run_module.runs().is_absolute()
        assert "runs" == run_module.runs().name

    def test_it_follows_drydock_home(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        assert run_module.runs() == tmp_path / "runs"

    def test_the_old_place_is_absolute_too(self):
        """This was the bug: `Path("runs")` resolved against wherever
        somebody was standing, so the office and the command line could
        disagree about which runs existed."""
        assert run_module._used_to_be().is_absolute()

    def test_neither_place_moves_when_the_directory_does(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path))
        here = (run_module.runs(), run_module._used_to_be())
        monkeypatch.chdir(tmp_path)
        assert (run_module.runs(), run_module._used_to_be()) == here

    def test_a_record_in_the_old_place_is_still_found(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        old = run_module._used_to_be()
        if not old.is_dir():
            pytest.skip("this checkout has no legacy runs directory")
        one = next(iter(old.glob("*.json")), None)
        if one is None:
            pytest.skip("no legacy records to find")
        monkeypatch.chdir(tmp_path)
        assert run_module._where(one.stem) == one

    def test_both_places_are_listed_once_each(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "home"))
        (tmp_path / "home" / "runs").mkdir(parents=True)
        (tmp_path / "home" / "runs" / "zz.json").write_text("{}")
        found = run_module._every_record()
        names = [p.name for p in found]
        assert "zz.json" in names
        assert len(names) == len(set(names))

    def test_saving_creates_the_home_when_it_is_not_there(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DRYDOCK_HOME", str(tmp_path / "nothing" / "here"))
        held = run_module.Run.start(tmp_path, "a task", [])
        held.save()
        assert held.path.exists()
        assert os.environ["DRYDOCK_HOME"] in str(held.path)
