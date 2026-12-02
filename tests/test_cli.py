from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from jsg_adventskalender import cli, service


def test_check_is_always_a_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(cli, "load_settings", lambda: None)
    monkeypatch.setattr(service, "check_once", lambda settings, today, **kwargs: calls.append(kwargs))

    result = CliRunner().invoke(cli.main, ["check", "--date", "2026-12-05"])
    assert result.exit_code == 0, result.output
    assert calls == [{"dry_run": True}]
    assert "--dry-run" not in CliRunner().invoke(cli.main, ["check", "--help"]).output


def test_invalid_config_is_reported_without_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('year = 2026\nadmin_email = "a@mail.example"\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JSG_CONFIG", str(config))
    monkeypatch.setenv("JSG_SMTP__HOST", "h")
    monkeypatch.setenv("JSG_SMTP__PASSWORD", "SuperSecret123")
    monkeypatch.setenv("JSG_SMTP__SENDER", "s")

    result = CliRunner().invoke(cli.main, ["check"])
    assert result.exit_code == 1
    assert "smtp.username: Field required" in result.output
    assert "SuperSecret123" not in result.output


def test_missing_config_file_is_reported_clearly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("JSG_CONFIG", str(tmp_path / "missing.toml"))
    result = CliRunner().invoke(cli.main, ["check"])
    assert result.exit_code == 1
    assert "missing.toml not found" in result.output
