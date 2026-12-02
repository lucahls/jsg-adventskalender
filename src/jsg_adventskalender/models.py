from pathlib import Path
from typing import Self

from pydantic import BaseModel


class Prize(BaseModel):
    """One row of a day's winner table."""

    number: int
    prize: str
    sponsor: str


class Win(BaseModel):
    """A prize together with the day it was drawn."""

    day: int
    prize: Prize


class State(BaseModel):
    """Persistent state for one advent calendar year."""

    year: int
    days: dict[int, list[Prize]] = {}
    """Parsed winner tables of all published days. A published day never changes."""
    notified: dict[int, int] = {}
    """Ticket number -> day it won. A number wins at most once, so it is never checked again."""
    alerts_sent: set[str] = set()
    """Keys of problems the admin was already told about, so each is mailed only once."""
    season_mail_sent: bool = False
    recap_sent: set[str] = set()
    """Addresses that already got the recap after the last day."""

    def winners(self) -> dict[int, Win]:
        """Index of all winning numbers, so checking a ticket is a single lookup."""
        return {
            prize.number: Win(day=day, prize=prize) for day, prizes in self.days.items() for prize in prizes
        }

    @classmethod
    def load(cls, state_dir: Path, year: int) -> Self:
        """Load the state of `year` from `state_dir`, or start empty if there is none yet."""
        path = state_dir / f"{year}.json"
        if path.exists():
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        return cls(year=year)

    def save(self, state_dir: Path) -> None:
        """Write the state atomically, so a crash never leaves a half-written file."""
        state_dir.mkdir(parents=True, exist_ok=True)
        path = state_dir / f"{self.year}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)
