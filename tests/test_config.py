import pytest
from pydantic import ValidationError

from jsg_adventskalender.config import SmtpSettings, describe_error


def test_describe_error_hides_secrets() -> None:
    with pytest.raises(ValidationError) as exc_info:
        SmtpSettings.model_validate({"host": "h", "password": "s3cr3t", "sender": "s"})
    assert "s3cr3t" in str(exc_info.value)  # pydantic's own message leaks it ...
    details = describe_error(exc_info.value)
    assert "s3cr3t" not in details  # ... ours doesn't
    assert "username: Field required" in details
