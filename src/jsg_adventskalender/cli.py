import logging
from datetime import date, datetime
from typing import TYPE_CHECKING

import click

# The service modules (pydantic, httpx) are imported inside the commands,
# so `--help` and `--version` start fast.
if TYPE_CHECKING:
    from jsg_adventskalender.config import Settings


@click.group()
@click.version_option(package_name="jsg-adventskalender")
def main() -> None:
    """Check the JSG advent calendar for winning ticket numbers."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


def load_settings() -> "Settings":
    """Load the config, reporting errors without input values (they may contain secrets)."""
    from jsg_adventskalender.config import Settings, describe_error

    try:
        return Settings()
    except Exception as e:
        raise click.ClickException(f"Invalid config:\n{describe_error(e)}") from None


@main.command()
def serve() -> None:
    """Run as a long-running service (used by systemd)."""
    from jsg_adventskalender.service import serve

    serve(load_settings())


@main.command()
@click.option("--dry-run", is_flag=True, help="Print mails instead of sending them and don't save state.")
@click.option(
    "--date",
    "today",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    default=None,
    help="Pretend today is YYYY-MM-DD.",
)
def check(dry_run: bool, today: datetime | None) -> None:
    """Run a single check now."""
    from jsg_adventskalender.service import check_once

    check_once(load_settings(), today.date() if today else date.today(), dry_run=dry_run)
