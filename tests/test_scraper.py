from pathlib import Path

import httpx
import pytest

from jsg_adventskalender import scraper
from jsg_adventskalender.models import Prize
from jsg_adventskalender.scraper import FetchError, ParseError, fetch, parse_day

FIXTURE = Path(__file__).parent / "fixtures" / "day1.html"


def test_parse_day1() -> None:
    prizes = parse_day(FIXTURE.read_text(encoding="utf-8"))
    assert len(prizes) == 21
    assert prizes[0] == Prize(number=3090, prize="1 Powerbank", sponsor="Allianz-Versicherung Marco Day")
    assert prizes[-1] == Prize(number=839, prize="1 Gutschein 15,-€", sponsor="Averdunkshof")
    assert Prize(number=252, prize="1 Autowäsche", sponsor="Autohaus Espey GmbH & Co. KG") in prizes


def test_parse_without_table() -> None:
    with pytest.raises(ParseError):
        parse_day("<html><body><p>Nichts hier</p></body></html>")


def test_parse_unexpected_row() -> None:
    html = """<div class="gewinne"><table>
    <tr><td>Los-Nr.</td><td>Gewinn</td><td>Sponsor</td></tr>
    <tr><td>12a</td><td>Preis</td><td>Sponsor</td></tr>
    </table></div>"""
    with pytest.raises(ParseError):
        parse_day(html)


def test_parse_non_ascii_digits_is_a_parse_error() -> None:
    html = """<div class="gewinne"><table>
    <tr><td>Los-Nr.</td><td>Gewinn</td><td>Sponsor</td></tr>
    <tr><td>12²</td><td>Preis</td><td>Sponsor</td></tr>
    </table></div>"""
    with pytest.raises(ParseError):
        parse_day(html)


def fake_client(statuses: list[int]) -> tuple[httpx.Client, list[int]]:
    """Client answering with `statuses` in order; also returns the list of answered statuses."""
    answered: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        answered.append(statuses[len(answered)])
        return httpx.Response(answered[-1], text="page")

    return httpx.Client(transport=httpx.MockTransport(handler)), answered


@pytest.fixture
def no_delays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scraper, "RETRY_DELAYS", (0, 0))


@pytest.mark.usefixtures("no_delays")
def test_fetch_retries_transient_errors() -> None:
    client, answered = fake_client([503, 429, 200])
    assert fetch(client, "https://example.com/1.html") == "page"
    assert answered == [503, 429, 200]


@pytest.mark.usefixtures("no_delays")
def test_fetch_gives_up_after_all_retries() -> None:
    client, answered = fake_client([503, 503, 503])
    with pytest.raises(FetchError):
        fetch(client, "https://example.com/1.html")
    assert len(answered) == 3


@pytest.mark.usefixtures("no_delays")
def test_fetch_does_not_retry_client_errors() -> None:
    client, answered = fake_client([403])
    with pytest.raises(FetchError):
        fetch(client, "https://example.com/1.html")
    assert answered == [403]


def test_fetch_not_published() -> None:
    client, _ = fake_client([404])
    assert fetch(client, "https://example.com/1.html") is None
