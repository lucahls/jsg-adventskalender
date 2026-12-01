import logging
import time
from importlib.metadata import version

import httpx
from selectolax.lexbor import LexborHTMLParser

from jsg_adventskalender.models import Prize

log = logging.getLogger(__name__)

USER_AGENT = (
    f"jsg-adventskalender-checker/{version('jsg-adventskalender')} (private, checks once or twice a day)"
)
RETRY_DELAYS = (10, 60, 300)
"""Seconds to wait before each retry of a failed request."""


class FetchError(Exception):
    """A page could not be downloaded, even after retries."""


class ParseError(Exception):
    """A page does not contain a winner table in the expected format."""


def make_client() -> httpx.Client:
    """Create the HTTP client used for all requests to the website."""
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=10, follow_redirects=True)


def day_url(base_url: str, year: int, day: int) -> str:
    """Return the URL of the page for `day` (1-24) of `year`."""
    return f"{base_url.rstrip('/')}/{year}/{day}.html"


def fetch(client: httpx.Client, url: str) -> str | None:
    """Return the page HTML, or None if it is not published yet (404).

    Other errors are retried after each delay in `RETRY_DELAYS`, then raised as `FetchError`.
    """
    for delay in (*RETRY_DELAYS, None):
        try:
            response = client.get(url)
            if response.status_code == httpx.codes.NOT_FOUND:
                return None
            response.raise_for_status()
            return response.text
        except httpx.HTTPError as e:
            if delay is None:
                raise FetchError(f"{url}: {e}") from e
            log.warning("Request to %s failed (%s), retrying in %ss", url, e, delay)
            time.sleep(delay)
    raise AssertionError("unreachable")


def parse_day(html: str) -> list[Prize]:
    """Parse the winner table (Los-Nr. | Gewinn | Sponsor) of a day page.

    Raises `ParseError` on any unexpected row, so layout changes are noticed instead of skipped.
    """
    rows = LexborHTMLParser(html).css("div.gewinne table tr")
    prizes: list[Prize] = []
    for index, row in enumerate(rows):
        cells = [cell.text(strip=True) for cell in row.css("td")]
        if not any(cells):
            continue
        if index == 0 and not cells[0].isdecimal():
            continue  # header row
        if len(cells) != 3 or not cells[0].isdecimal():
            raise ParseError(f"unexpected table row: {cells}")
        prizes.append(Prize(number=int(cells[0]), prize=cells[1], sponsor=cells[2]))
    if not prizes:
        raise ParseError("no winner table found")
    return prizes
