import logging
from datetime import date, datetime

import click

# The service modules (pydantic, httpx) are imported inside the commands,
# so `--help` and `--version` start fast.


@click.group()
@click.version_option(package_name="jsg-adventskalender")
def main() -> None:
    """Check the JSG advent calendar for winning ticket numbers."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


@main.command()
def serve() -> None:
    """Run as a long-running service (used by systemd)."""
    from jsg_adventskalender.service import serve

    serve()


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
    from jsg_adventskalender.config import Settings
    from jsg_adventskalender.service import check_once

    check_once(Settings(), today.date() if today else date.today(), dry_run=dry_run)
