import pytest
from pydantic import ValidationError

from jsg_adventskalender.config import Settings, SmtpSettings, describe_error


def test_describe_error_hides_secrets() -> None:
    with pytest.raises(ValidationError) as exc_info:
        SmtpSettings.model_validate({"host": "h", "password": "s3cr3t", "sender": "s"})
    assert "s3cr3t" in str(exc_info.value)  # pydantic's own message leaks it ...
    details = describe_error(exc_info.value)
    assert "s3cr3t" not in details  # ... ours doesn't
    assert "username: Field required" in details


def test_check_times_must_not_be_empty() -> None:
    with pytest.raises(ValidationError, match="check_times"):
        Settings(
            year=2026,
            admin_email="admin@mail.example",
            check_times=[],
            smtp=SmtpSettings(host="h", username="u", password="p", sender="s"),
        )
