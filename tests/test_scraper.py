from pathlib import Path

import pytest

from jsg_adventskalender.models import Prize
from jsg_adventskalender.scraper import ParseError, parse_day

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
