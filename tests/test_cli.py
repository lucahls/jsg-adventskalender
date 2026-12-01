from pathlib import Path

import pytest
from click.testing import CliRunner

from jsg_adventskalender import cli


def test_invalid_config_is_reported_without_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('year = 2026\nadmin_email = "a@example.com"\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JSG_CONFIG", str(config))
    monkeypatch.setenv("JSG_SMTP__HOST", "h")
    monkeypatch.setenv("JSG_SMTP__PASSWORD", "SuperSecret123")
    monkeypatch.setenv("JSG_SMTP__SENDER", "s")

    result = CliRunner().invoke(cli.main, ["check"])
    assert result.exit_code == 1
    assert "smtp.username: Field required" in result.output
    assert "SuperSecret123" not in result.output
