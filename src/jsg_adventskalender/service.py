import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta

import httpx

from jsg_adventskalender.config import Settings, SmtpSettings, Ticket, describe_error
from jsg_adventskalender.mail import Mailer, error_mail, recap_mail, season_mail, win_mail
from jsg_adventskalender.models import State
from jsg_adventskalender.scraper import FetchError, ParseError, day_url, fetch, make_client, parse_day

log = logging.getLogger(__name__)

LAST_DAY = 24
MAX_SLEEP = 3600.0
"""Sleep in chunks so clock changes (DST, NTP) are picked up."""
REPORT_COOLDOWN = timedelta(hours=24)
"""Minimum time between two mails about the same ongoing error."""
CHECK_FAILED = "Prüflauf fehlgeschlagen"
CONFIG_INVALID = "Konfiguration ungültig"


class Checker:
    """One check run for a given date.

    Args:
        settings: The current configuration.
        today: Date to check for; decides the year and which days are due.
        client: HTTP client for the website.
        mailer: Sends win mails and problem reports.
        persist: Save state changes to disk (disabled for dry runs).
    """

    def __init__(
        self, settings: Settings, today: date, client: httpx.Client, mailer: Mailer, *, persist: bool = True
    ) -> None:
        self.settings = settings
        self.today = today
        self.client = client
        self.mailer = mailer
        self.persist = persist
        self.state = State.load(settings.state_dir, today.year)

    def save(self) -> None:
        """Save the state, unless persisting is disabled."""
        if self.persist:
            self.state.save(self.settings.state_dir)

    def alert(self, key: str, error: str, details: str) -> None:
        """Mail a problem to the admin, at most once per key and year.

        Args:
            key: Identifies the problem for deduplication, e.g. `parse:3`.
            error: Short description, also used in the subject.
            details: Specific error message and hints on what to check.
        """
        if key in self.state.alerts_sent:
            return
        try:
            self.mailer.send([self.settings.admin_email], *error_mail(error, details))
        except Exception:
            log.exception("Could not send alert %r", key)
            return
        self.state.alerts_sent.add(key)
        self.save()

    def run(self) -> None:
        """Send the yearly season mail if due, fetch new days and notify winners."""
        if self.today.month != 12:
            log.info("Not December, nothing to do")
            return

        if not self.state.season_mail_sent:
            try:
                self.mailer.send([self.settings.admin_email], *season_mail(self.settings, self.today.year))
            except Exception:
                log.exception("Could not send season mail, retrying next run")
            else:
                self.state.season_mail_sent = True
                self.save()

        if self.settings.year != self.today.year:
            log.warning("Config is for %s, not %s: skipping checks", self.settings.year, self.today.year)
            return

        self.update_days()
        self.check_tickets()
        self.send_recap()

    def update_days(self) -> None:
        """Fetch every published day that is not cached yet."""
        first_request = True
        for day in range(1, min(self.today.day, LAST_DAY) + 1):
            if day in self.state.days:
                continue
            if not first_request:
                time.sleep(self.settings.request_delay)
            first_request = False

            url = day_url(self.settings.base_url, self.today.year, day)
            try:
                html = fetch(self.client, url)
                if html is None:
                    log.info("Day %d not published yet", day)
                    if day < self.today.day:
                        self.alert(
                            f"missing:{day}",
                            f"Tag {day} fehlt",
                            f"Die Seite für den {day}. Dezember ist immer noch nicht verfügbar:\n{url}",
                        )
                    continue
                prizes = parse_day(html)
            except FetchError as e:
                log.error("Fetching day %d failed: %s", day, e)
                self.alert(
                    f"fetch:{day}",
                    f"Tag {day} konnte nicht abgerufen werden",
                    f"Abruf auch nach mehreren Versuchen fehlgeschlagen:\n{e}",
                )
                continue
            except ParseError as e:
                log.error("Parsing day %d failed: %s", day, e)
                self.alert(
                    f"parse:{day}",
                    f"Tag {day} konnte nicht gelesen werden",
                    f"Die Gewinnertabelle hat ein unerwartetes Format ({e}).\n"
                    f"Bitte Seite und Parser prüfen:\n{url}",
                )
                continue

            log.info("Day %d: %d prizes", day, len(prizes))
            self.state.days[day] = prizes
            self.save()

    def check_tickets(self) -> None:
        """Look up every ticket that has not won yet in the index of all winners."""
        winners = self.state.winners()
        for ticket in self.settings.tickets:
            if ticket.number in self.state.notified:
                continue
            win = winners.get(ticket.number)
            if win is None:
                continue
            log.info("Ticket %d won on day %d", ticket.number, win.day)
            url = day_url(self.settings.base_url, self.today.year, win.day)
            try:
                self.mailer.send(ticket.notify, *win_mail(ticket, win, self.state.days[win.day], url))
            except Exception:
                log.exception("Could not send win mail for %d, retrying next run", ticket.number)
                continue
            self.state.notified[ticket.number] = win.day
            self.save()

    def send_recap(self) -> None:
        """Once all days are published, send every recipient a recap of the tickets they are subscribed to."""
        if len(self.state.days) < LAST_DAY:
            return
        subscriptions: dict[str, list[Ticket]] = {}
        for ticket in self.settings.tickets:
            for address in ticket.notify:
                subscriptions.setdefault(address, []).append(ticket)

        for address, tickets in subscriptions.items():
            if address in self.state.recap_sent:
                continue
            try:
                self.mailer.send([address], *recap_mail(tickets, self.state))
            except Exception:
                log.exception("Could not send recap mail to %s, retrying next run", address)
                continue
            self.state.recap_sent.add(address)
            self.save()


def check_once(settings: Settings, today: date, *, dry_run: bool = False) -> None:
    """Run a single check. A dry run prints mails instead of sending and saves nothing."""
    mailer = Mailer(settings.smtp, dry_run=dry_run)
    with make_client() as client:
        Checker(settings, today, client, mailer, persist=not dry_run).run()


def next_run(now: datetime, settings: Settings) -> datetime:
    """Return the first configured check time after `now`."""
    candidates = [
        datetime.combine(now.date() + timedelta(days=offset), t)
        for offset in (0, 1)
        for t in settings.check_times
    ]
    return min(c for c in candidates if c > now)


class ErrorReporter:
    """Mails errors of the service loop to the admin, without flooding them.

    An error is identified by its title and exception type, not its full text (which may contain changing
    details). While it persists, it is mailed at most once per `REPORT_COOLDOWN`; once it is resolved,
    it is mailed right away if it happens again.

    Args:
        mailer_factory: Creates the mailer from the SMTP settings current at the time of the report.
        clock: Returns the current time.
    """

    def __init__(
        self,
        mailer_factory: Callable[[SmtpSettings], Mailer] = Mailer,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.mailer_factory = mailer_factory
        self.clock = clock
        self.last_sent: dict[tuple[str, str], datetime] = {}

    def report(self, settings: Settings, error: str, exc: Exception, intro: str = "") -> None:
        """Mail `exc` to the admin, unless the same kind of error was mailed recently.

        Args:
            settings: Mail server and admin address to use.
            error: Short description, also used in the subject and to identify the error.
            exc: The exception; described without input values, which may contain secrets.
            intro: Text placed before the error description.
        """
        key = (error, type(exc).__name__)
        now = self.clock()
        sent = self.last_sent.get(key)
        if sent is not None and now - sent < REPORT_COOLDOWN:
            log.info("Already reported %r at %s, not mailing it again yet", error, sent)
            return
        try:
            mailer = self.mailer_factory(settings.smtp)
            mailer.send([settings.admin_email], *error_mail(error, intro + describe_error(exc)))
        except Exception:
            log.exception("Could not send error mail")
            return
        self.last_sent[key] = now

    def resolved(self, error: str) -> None:
        """Forget the reports of `error`, so it is mailed right away if it happens again."""
        self.last_sent = {key: sent for key, sent in self.last_sent.items() if key[0] != error}


def serve(settings: Settings) -> None:
    """Run forever: check once at startup, then at every configured check time.

    Args:
        settings: The initial configuration; it is reloaded before every later check.
    """
    reporter = ErrorReporter()
    while True:
        try:
            check_once(settings, date.today())
        except Exception as e:
            log.exception("Check run failed")
            reporter.report(settings, CHECK_FAILED, e)
        else:
            reporter.resolved(CHECK_FAILED)

        wake = next_run(datetime.now(), settings)
        log.info("Next check at %s", wake.isoformat(timespec="minutes"))
        while (remaining := (wake - datetime.now()).total_seconds()) > 0:
            time.sleep(min(remaining, MAX_SLEEP))

        try:
            settings = Settings.load()  # pick up config changes without a restart
        except Exception as e:
            log.error("Invalid config, keeping the previous one:\n%s", describe_error(e))
            intro = "Die vorherige Konfiguration wird weiter verwendet.\n\n"
            reporter.report(settings, CONFIG_INVALID, e, intro)
        else:
            reporter.resolved(CONFIG_INVALID)
