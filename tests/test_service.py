from datetime import date, datetime, time, timedelta
from pathlib import Path

import httpx
import pytest

from jsg_adventskalender import scraper
from jsg_adventskalender.config import Settings, SmtpSettings, Ticket
from jsg_adventskalender.mail import Mailer
from jsg_adventskalender.service import Checker, ErrorReporter, next_run

DAY1 = (Path(__file__).parent / "fixtures" / "day1.html").read_text(encoding="utf-8")


class FakeMailer(Mailer):
    def __init__(self) -> None:
        self.sent: list[tuple[list[str], str, str]] = []

    def send(self, to: list[str], subject: str, body: str) -> None:
        self.sent.append((to, subject, body))


def make_settings(tmp_path: Path, tickets: list[Ticket], year: int = 2026) -> Settings:
    return Settings(
        year=year,
        admin_email="admin@mail.example",
        tickets=tickets,
        state_dir=tmp_path,
        request_delay=0,
        smtp=SmtpSettings(host="localhost", username="u", password="p", sender="s@mail.example"),
    )


class Site:
    """Fake website: serves the given days, 404 for everything else, records requests."""

    def __init__(self, pages: dict[int, str]) -> None:
        self.pages = pages
        self.requests: list[str] = []

    def client(self) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request.url.path)
            day = int(request.url.path.rsplit("/", 1)[1].removesuffix(".html"))
            if day in self.pages:
                return httpx.Response(200, text=self.pages[day])
            return httpx.Response(404)

        return httpx.Client(transport=httpx.MockTransport(handler))


def run(settings: Settings, site: Site, today: date, mailer: FakeMailer) -> Checker:
    checker = Checker(settings, today, site.client(), mailer)
    checker.run()
    return checker


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scraper, "RETRY_DELAYS", (0,))


def test_win_is_notified_once_and_days_are_cached(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, [Ticket(number=3090, owner="Max", notify=["max@mail.example"])])
    site = Site({1: DAY1})
    mailer = FakeMailer()

    run(settings, site, date(2026, 12, 1), mailer)
    to, subject, body = mailer.sent[-1]
    assert to == ["max@mail.example"]
    assert "3090" in subject
    assert "1 Powerbank" in body and "Averdunkshof" in body  # own prize and other prizes of the day
    assert "10x  1 Autowäsche" in body  # prizes of the day are summarized
    assert "1610" not in body  # without the other winning numbers
    assert mailer.sent[0][0] == ["admin@mail.example"]  # season start mail
    assert len(mailer.sent) == 2

    run(settings, site, date(2026, 12, 1), mailer)
    assert len(mailer.sent) == 2  # no duplicate notification
    assert site.requests.count("/foerderverein/adventskalender/2026/1.html") == 1  # cached


def test_ticket_added_later_is_checked_against_past_days(tmp_path: Path) -> None:
    site = Site({1: DAY1})
    mailer = FakeMailer()
    run(make_settings(tmp_path, []), site, date(2026, 12, 1), mailer)

    settings = make_settings(tmp_path, [Ticket(number=839, owner="Oma", notify=["oma@mail.example"])])
    run(settings, site, date(2026, 12, 2), mailer)
    assert mailer.sent[-1][0] == ["oma@mail.example"]
    assert site.requests.count("/foerderverein/adventskalender/2026/1.html") == 1


def test_missing_past_day_alerts_admin_once(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, [])
    site = Site({1: DAY1})
    mailer = FakeMailer()

    run(settings, site, date(2026, 12, 2), mailer)  # day 2 is today: not yet overdue
    assert len(mailer.sent) == 1  # only the season mail

    run(settings, site, date(2026, 12, 3), mailer)
    run(settings, site, date(2026, 12, 3), mailer)
    alerts = [subject for _, subject, _ in mailer.sent if "Tag 2" in subject]
    assert len(alerts) == 1


def test_stale_config_sends_reminder_and_skips_checks(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path, [Ticket(number=3090, owner="Max", notify=["max@mail.example"])], year=2025
    )
    site = Site({1: DAY1})
    mailer = FakeMailer()

    run(settings, site, date(2026, 12, 1), mailer)
    assert len(mailer.sent) == 1
    assert "Konfiguration aktualisieren" in mailer.sent[0][1]
    assert site.requests == []


def test_outside_december_does_nothing(tmp_path: Path) -> None:
    site = Site({1: DAY1})
    mailer = FakeMailer()
    run(make_settings(tmp_path, []), site, date(2026, 11, 30), mailer)
    assert mailer.sent == [] and site.requests == []


def test_next_run(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, [])
    assert settings.check_times == [time(12), time(20)]
    assert next_run(datetime(2026, 12, 1, 13, 0), settings) == datetime(2026, 12, 1, 20, 0)
    assert next_run(datetime(2026, 12, 1, 21, 0), settings) == datetime(2026, 12, 2, 12, 0)


class FailingMailer(FakeMailer):
    """Fails to send to the admin, delivers everything else."""

    def send(self, to: list[str], subject: str, body: str) -> None:
        if to == ["admin@mail.example"]:
            raise OSError("SMTP down")
        super().send(to, subject, body)


def test_failing_season_mail_does_not_block_checks(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, [Ticket(number=3090, owner="Max", notify=["max@mail.example"])])
    site = Site({1: DAY1})

    checker = run(settings, site, date(2026, 12, 1), FailingMailer())
    assert not checker.state.season_mail_sent
    assert 3090 in checker.state.notified  # win mail still sent

    mailer = FakeMailer()
    run(settings, site, date(2026, 12, 1), mailer)
    # season mail retried, no duplicate win mail
    assert [to for to, _, _ in mailer.sent] == [["admin@mail.example"]]


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0)

    def __call__(self) -> datetime:
        return self.now


def test_error_reports_are_rate_limited_until_resolved(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, [])
    mailer, clock = FakeMailer(), Clock()
    reporter = ErrorReporter(mailer_factory=lambda smtp: mailer, clock=clock)

    reporter.report(settings, "Kaputt", OSError("details 1"))
    clock.now += timedelta(hours=12)
    reporter.report(settings, "Kaputt", OSError("details 2"))  # same kind of error: not mailed again yet
    assert len(mailer.sent) == 1
    reporter.report(settings, "Kaputt", ValueError("other"))  # different exception type: mailed
    assert len(mailer.sent) == 2

    clock.now += timedelta(hours=12)
    reporter.report(settings, "Kaputt", OSError("details 3"))  # cooldown over: reminder
    assert len(mailer.sent) == 3

    reporter.resolved("Kaputt")
    reporter.report(settings, "Kaputt", OSError("details 4"))  # recurs after being resolved: mailed at once
    assert len(mailer.sent) == 4
    assert "details 4" in mailer.sent[-1][2]


def test_failed_error_mail_is_retried(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, [])
    reporter = ErrorReporter(mailer_factory=lambda smtp: FailingMailer())
    reporter.report(settings, "Kaputt", OSError("x"))
    assert reporter.last_sent == {}  # not recorded, so the next run tries again


def test_recap_goes_once_to_every_recipient_with_their_tickets(tmp_path: Path) -> None:
    tickets = [
        Ticket(number=3090, owner="Max", notify=["max@mail.example", "eltern@mail.example"]),
        Ticket(number=3091, owner="Oma", notify=["oma@mail.example", "eltern@mail.example"]),
    ]
    settings = make_settings(tmp_path, tickets)
    site = Site(dict.fromkeys(range(1, 24), DAY1))
    mailer = FakeMailer()

    run(settings, site, date(2026, 12, 24), mailer)  # day 24 not published yet
    assert not any("Abschlussbilanz" in subject for _, subject, _ in mailer.sent)

    site.pages[24] = DAY1
    run(settings, site, date(2026, 12, 25), mailer)
    run(settings, site, date(2026, 12, 26), mailer)
    recaps = {to[0]: body for to, subject, body in mailer.sent if "Abschlussbilanz" in subject}
    assert len(recaps) == 3  # one each, no duplicates

    assert "Hallo Max," in recaps["max@mail.example"]
    assert "Dein Los hat gewonnen" in recaps["max@mail.example"]
    assert "3091" not in recaps["max@mail.example"]

    assert "Leider hat dein Los diesmal nicht gewonnen" in recaps["oma@mail.example"]
    assert "3091  Oma: kein Gewinn" in recaps["oma@mail.example"]

    family = recaps["eltern@mail.example"]
    assert "Hallo Max und Oma," in family
    assert "1 von 2 Losen hat gewonnen" in family
    assert "3090  Max: gewonnen am " in family
    assert "Insgesamt wurden 504 Preise verlost" in family
    assert "1. Dezember:\n    1x  1 Powerbank (Allianz-Versicherung Marco Day)" in family
    assert "   10x  1 Autowäsche (Autohaus Espey GmbH & Co. KG)" in family
    assert "24. Dezember:" in family


def test_failed_recap_is_retried_only_for_that_recipient(tmp_path: Path) -> None:
    tickets = [
        Ticket(number=1, owner="Max", notify=["max@mail.example"]),
        Ticket(number=2, owner="Oma", notify=["oma@mail.example"]),
    ]
    settings = make_settings(tmp_path, tickets)
    site = Site(dict.fromkeys(range(1, 25), DAY1))

    class FlakyMailer(FakeMailer):
        def send(self, to: list[str], subject: str, body: str) -> None:
            if to == ["oma@mail.example"]:
                raise OSError("SMTP down")
            super().send(to, subject, body)

    run(settings, site, date(2026, 12, 24), FlakyMailer())
    mailer = FakeMailer()
    run(settings, site, date(2026, 12, 25), mailer)
    assert [to for to, _, _ in mailer.sent] == [["oma@mail.example"]]
