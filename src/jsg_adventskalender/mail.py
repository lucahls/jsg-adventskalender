import logging
import smtplib
import ssl
from collections import Counter
from email.message import EmailMessage
from email.utils import formataddr
from importlib.resources import files
from string import Template

from jsg_adventskalender.config import Settings, SmtpSettings, Ticket
from jsg_adventskalender.models import Prize, State, Win

log = logging.getLogger(__name__)

SENDER_NAME = "JSG Adventskalender"


class Mailer:
    """Sends plain-text mails via SMTP.

    Args:
        smtp: Mail server connection details.
        dry_run: Print mails to stdout instead of sending them.
    """

    def __init__(self, smtp: SmtpSettings, *, dry_run: bool = False) -> None:
        self.smtp = smtp
        self.dry_run = dry_run

    def send(self, to: list[str], subject: str, body: str) -> None:
        """Send one mail to all addresses in `to`."""
        if self.dry_run:
            print(f"--- [dry run] mail to {', '.join(to)} ---\nSubject: {subject}\n\n{body}")
            return

        msg = EmailMessage()
        msg["From"] = formataddr((SENDER_NAME, self.smtp.sender))
        msg["To"] = ", ".join(to)
        msg["Subject"] = subject
        msg.set_content(body)

        context = ssl.create_default_context()
        if self.smtp.security == "ssl":
            server = smtplib.SMTP_SSL(self.smtp.host, self.smtp.port, context=context, timeout=30)
        else:
            server = smtplib.SMTP(self.smtp.host, self.smtp.port, timeout=30)
        with server:
            if self.smtp.security == "starttls":
                server.starttls(context=context)
            server.login(self.smtp.username, self.smtp.password.get_secret_value())
            server.send_message(msg)
        log.info("Sent mail %r to %s", subject, to)


def render(name: str, **values: object) -> tuple[str, str]:
    """Render `templates/<name>.txt` and return `(subject, body)`.

    A template is a `Subject: ...` line, a blank line, then the body. Placeholders use
    `string.Template` syntax (`$name`); a missing value raises `KeyError`.
    """
    text = files(__package__).joinpath("templates", f"{name}.txt").read_text(encoding="utf-8")
    header, _, body = Template(text).substitute(values).partition("\n\n")
    return header.removeprefix("Subject: "), body


def prize_summary(prizes: list[Prize]) -> str:
    """List a day's prizes grouped by prize and sponsor with their count, without ticket numbers."""
    counts = Counter((p.prize, p.sponsor) for p in prizes)
    return "\n".join(f"  {n:>3}x  {prize} ({sponsor})" for (prize, sponsor), n in counts.items())


def win_mail(ticket: Ticket, win: Win, all_prizes: list[Prize], url: str) -> tuple[str, str]:
    """Build the mail telling a ticket owner they won.

    Args:
        ticket: The winning ticket.
        win: The prize it won and the day it was drawn.
        all_prizes: All prizes of that day, summarized in the mail.
        url: Link to the day's page.
    """
    return render(
        "win",
        owner=ticket.owner,
        number=ticket.number,
        day=win.day,
        prize=win.prize.prize,
        sponsor=win.prize.sponsor,
        prizes=prize_summary(all_prizes),
        url=url,
    )


def season_mail(settings: Settings, year: int) -> tuple[str, str]:
    """Build the yearly mail to the admin at the start of December.

    Lists the watched tickets if the config is for `year`, otherwise asks to update the config.
    """
    if settings.year != year:
        return render("season_update_config", year=year, config_year=settings.year)
    tickets = "\n".join(f"  {t.number:>4}  {t.owner} -> {', '.join(t.notify)}" for t in settings.tickets)
    return render("season_started", year=year, tickets=tickets or "  (keine)")


def recap_mail(tickets: list[Ticket], state: State) -> tuple[str, str]:
    """Build the mail after the last day for one recipient: the result of their tickets and all prizes.

    Args:
        tickets: The tickets the recipient is subscribed to.
        state: The year's state with all days.
    """
    winners = state.winners()
    lines = []
    for t in tickets:
        win = winners.get(t.number)
        if win is None:
            result = "kein Gewinn"
        else:
            result = f"gewonnen am {win.day}. Dezember: {win.prize.prize} ({win.prize.sponsor})"
        lines.append(f"  {t.number:>4}  {t.owner}: {result}")

    won = sum(t.number in winners for t in tickets)
    if len(tickets) == 1:
        summary = "Dein Los hat gewonnen! 🎉" if won else "Leider hat dein Los diesmal nicht gewonnen."
    elif won:
        summary = f"{won} von {len(tickets)} Losen {'hat' if won == 1 else 'haben'} gewonnen! 🎉"
    else:
        summary = f"Leider hat diesmal keines der {len(tickets)} Lose gewonnen."

    owners = list(dict.fromkeys(t.owner for t in tickets))
    days = [f"{day}. Dezember:\n{prize_summary(prizes)}" for day, prizes in sorted(state.days.items())]

    return render(
        "recap",
        year=state.year,
        owners=" und ".join(filter(None, [", ".join(owners[:-1]), owners[-1]])),
        summary=summary,
        tickets="\n".join(lines),
        total=sum(len(prizes) for prizes in state.days.values()),
        prizes="\n\n".join(days),
    )


def error_mail(error: str, details: str) -> tuple[str, str]:
    """Build a problem report for the admin.

    Args:
        error: Short description, also used in the subject.
        details: Specific error message and hints on what to check.
    """
    return render("error", error=error, details=details)
