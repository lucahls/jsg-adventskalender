import logging
import time
from importlib.metadata import version

import httpx
from bs4 import BeautifulSoup

from jsg_adventskalender.models import Prize

log = logging.getLogger(__name__)

USER_AGENT = (
    f"jsg-adventskalender-checker/{version('jsg-adventskalender')} "
    "(+https://github.com/lucahls/jsg-adventskalender; checks once or twice a day)"
)
RETRY_DELAYS = (10, 60, 300)
"""Seconds to wait before each retry of a request that failed with a transient error."""
RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
"""HTTP status codes worth retrying: rate limiting and temporary server problems."""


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

    Transient errors (network problems, 429, 5xx) are retried after each delay in `RETRY_DELAYS`.
    Other errors, or a transient one that persists, are raised as `FetchError`.
    """
    delays = iter(RETRY_DELAYS)
    while True:
        try:
            response = client.get(url)
            if response.status_code == httpx.codes.NOT_FOUND:
                return None
            response.raise_for_status()
            return response.text
        except httpx.HTTPError as e:
            delay = next(delays, None)
            if delay is None or not is_transient(e):
                raise FetchError(f"{url}: {e}") from e
            log.warning("Request to %s failed (%s), retrying in %ss", url, e, delay)
            time.sleep(delay)


def is_transient(error: httpx.HTTPError) -> bool:
    """Whether retrying the request later might succeed."""
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in RETRY_STATUS_CODES
    return isinstance(error, httpx.TransportError)


def parse_day(html: str) -> list[Prize]:
    """Parse the winner table (Los-Nr. | Gewinn | Sponsor) of a day page.

    Raises `ParseError` on any unexpected row, so layout changes are noticed instead of skipped.
    """
    rows = BeautifulSoup(html, "html.parser").select("div.gewinne table tr")
    prizes: list[Prize] = []
    for index, row in enumerate(rows):
        cells = [cell.get_text(strip=True) for cell in row.select("td")]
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
