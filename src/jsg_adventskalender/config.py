import os
from datetime import time
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, Field, SecretStr, ValidationError, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

CONFIG_ENV_VAR = "JSG_CONFIG"
DEFAULT_CONFIG_PATH = Path("config.toml")


class Ticket(BaseModel):
    """A ticket number to watch and who to notify when it wins."""

    number: int = Field(ge=1, le=9999)
    owner: str
    """Name used in the greeting of the win mail."""
    notify: list[str] = Field(min_length=1)
    """Email addresses to notify."""


class SmtpSettings(BaseModel):
    """Connection details of the outgoing mail server."""

    host: str
    port: int = 587
    security: Literal["starttls", "ssl"] = "starttls"
    """`starttls` (usually port 587) or implicit TLS via `ssl` (usually port 465)."""
    username: str
    password: SecretStr
    sender: str


class Settings(BaseSettings):
    """Loaded from the TOML file at $JSG_CONFIG, overridable via JSG_* environment variables.

    No `.env` file is read implicitly: under systemd the variables come from `EnvironmentFile=`,
    in development from `uv run --env-file .env`.
    """

    model_config = SettingsConfigDict(
        env_prefix="JSG_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    year: int
    """Year the configured ticket numbers belong to. Tickets are only checked in that year."""
    admin_email: str
    """Receives yearly reminders and problem reports."""
    tickets: list[Ticket] = []
    check_times: list[time] = Field(default=[time(12, 0), time(20, 0)], min_length=1)
    """Local times of day at which the service runs a check."""
    base_url: str = "https://www.jsg-nv.de/foerderverein/adventskalender"
    state_dir: Path = Path("state")
    request_delay: float = 2.0
    """Seconds to wait between two requests to the website."""
    smtp: SmtpSettings

    @model_validator(mode="after")
    def _unique_numbers(self) -> Self:
        """Reject configs that list the same ticket number twice."""
        numbers = [t.number for t in self.tickets]
        duplicates = sorted({n for n in numbers if numbers.count(n) > 1})
        if duplicates:
            raise ValueError(f"duplicate ticket numbers: {duplicates}")
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Use init arguments, then env vars, then the TOML file; no `.env` or secrets directory."""
        return (
            init_settings,
            env_settings,
            TomlConfigSettingsSource(settings_cls, toml_file=config_path()),
        )

    @classmethod
    def load(cls) -> Self:
        """Load the settings, failing clearly if the config file does not exist.

        Without this check, a missing file is silently treated as empty, which only shows up
        as confusing "Field required" errors.
        """
        path = config_path()
        if not path.is_file():
            raise FileNotFoundError(f"config file {path.absolute()} not found (set ${CONFIG_ENV_VAR})")
        return cls()


def config_path() -> Path:
    """Path of the TOML config file: $JSG_CONFIG, or `config.toml` in the working directory."""
    return Path(os.environ.get(CONFIG_ENV_VAR, DEFAULT_CONFIG_PATH))


def describe_error(error: Exception) -> str:
    """Describe an error for logs and mails, without the offending input values.

    Pydantic's own message includes the input, e.g. the whole `smtp` section with the password.
    """
    if isinstance(error, ValidationError):
        return "\n".join(f"{'.'.join(map(str, e['loc'])) or 'config'}: {e['msg']}" for e in error.errors())
    return f"{type(error).__name__}: {error}"
