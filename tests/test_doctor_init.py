"""Tests for Phase 11 — doctor and init CLI commands."""
from __future__ import annotations




class TestDoctorCommand:
    def _run_doctor(self, tmp_path, monkeypatch, hermes_home=None):
        from zellandine import hermes_api

        home = hermes_home or tmp_path
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(home))
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": [], "user": []})

        from zellandine.cli import _cmd_doctor
        import argparse

        args = argparse.Namespace(artifact_root=None)
        lines = []

        def fake_print(s="", **kw):
            lines.append(s)

        import builtins
        monkeypatch.setattr(builtins, "print", fake_print)
        exit_code = _cmd_doctor(args)
        return exit_code, "\n".join(lines)

    def test_doctor_returns_ok_for_minimal_fake_home(self, tmp_path, monkeypatch):
        # Create minimal valid hermes home
        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        (hermes_home / "zellandine").mkdir()

        exit_code, output = self._run_doctor(tmp_path, monkeypatch, hermes_home)
        assert exit_code == 0

    def test_doctor_output_is_line_oriented(self, tmp_path, monkeypatch):
        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        (hermes_home / "zellandine").mkdir()

        exit_code, output = self._run_doctor(tmp_path, monkeypatch, hermes_home)
        # Each line should start with OK, WARN, or FAIL
        for line in output.splitlines():
            if line.strip():
                assert line.startswith(("OK", "WARN", "FAIL")), (
                    f"Unexpected line format: {line!r}"
                )

    def test_doctor_fails_without_hermes_home(self, tmp_path, monkeypatch):
        from zellandine import hermes_api

        nonexistent = tmp_path / "no_such_dir"
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(nonexistent))

        from zellandine.cli import _cmd_doctor
        import argparse
        import builtins

        args = argparse.Namespace(artifact_root=None)
        lines = []
        monkeypatch.setattr(builtins, "print", lambda s="", **kw: lines.append(s))
        exit_code = _cmd_doctor(args)
        output = "\n".join(lines)
        assert exit_code == 1 or "FAIL" in output


class TestInitCommand:
    def _run_init(self, tmp_path, monkeypatch, force=False, dry_run=False):
        from zellandine import hermes_api

        hermes_home = tmp_path / ".hermes"
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(hermes_home))

        from zellandine.cli import _cmd_init
        import argparse
        import builtins

        args = argparse.Namespace(force=force, dry_run=dry_run, artifact_root=None)
        lines = []
        monkeypatch.setattr(builtins, "print", lambda s="", **kw: lines.append(s))
        exit_code = _cmd_init(args)
        return exit_code, hermes_home, "\n".join(lines)

    def test_init_creates_zellandine_directory(self, tmp_path, monkeypatch):
        exit_code, hermes_home, _ = self._run_init(tmp_path, monkeypatch)
        assert exit_code == 0
        assert (hermes_home / "zellandine").is_dir()

    def test_init_does_not_overwrite_existing_config(self, tmp_path, monkeypatch):
        from zellandine import hermes_api

        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        (hermes_home / "zellandine").mkdir()
        config_path = hermes_home / "zellandine" / "config.yaml"
        config_path.write_text("apply_mode: manual\n", encoding="utf-8")

        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(hermes_home))

        from zellandine.cli import _cmd_init
        import argparse
        import builtins

        args = argparse.Namespace(force=False, dry_run=False, artifact_root=None)
        monkeypatch.setattr(builtins, "print", lambda s="", **kw: None)
        _cmd_init(args)
        # Config should be unchanged
        assert config_path.read_text(encoding="utf-8") == "apply_mode: manual\n"

    def test_init_force_overwrites_config(self, tmp_path, monkeypatch):
        from zellandine import hermes_api

        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        (hermes_home / "zellandine").mkdir()
        config_path = hermes_home / "zellandine" / "config.yaml"
        config_path.write_text("old: content\n", encoding="utf-8")

        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(hermes_home))

        from zellandine.cli import _cmd_init
        import argparse
        import builtins

        args = argparse.Namespace(force=True, dry_run=False, artifact_root=None)
        monkeypatch.setattr(builtins, "print", lambda s="", **kw: None)
        _cmd_init(args)
        content = config_path.read_text(encoding="utf-8")
        assert "old: content" not in content

    def test_init_is_idempotent(self, tmp_path, monkeypatch):
        from zellandine import hermes_api

        hermes_home = tmp_path / ".hermes"
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(hermes_home))

        from zellandine.cli import _cmd_init
        import argparse
        import builtins

        args = argparse.Namespace(force=False, dry_run=False, artifact_root=None)
        monkeypatch.setattr(builtins, "print", lambda s="", **kw: None)
        _cmd_init(args)
        _cmd_init(args)
        # Should not crash
        assert (hermes_home / "zellandine").is_dir()

    def test_init_dry_run_creates_nothing(self, tmp_path, monkeypatch):
        from zellandine import hermes_api

        hermes_home = tmp_path / ".hermes"
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(hermes_home))

        from zellandine.cli import _cmd_init
        import argparse
        import builtins

        args = argparse.Namespace(force=False, dry_run=True, artifact_root=None)
        monkeypatch.setattr(builtins, "print", lambda s="", **kw: None)
        _cmd_init(args)
        # Nothing should be created
        assert not hermes_home.exists()
