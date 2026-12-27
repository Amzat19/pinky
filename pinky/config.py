"""Settings. None of them is a secret: credentials live in Fly connectors, not here."""
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass
class Config:
    owner_name: str = "Maya Cole"
    inbox: str = ""
    timezone: str = "Africa/Lagos"
    model: str = "gemini-3.1-flash-lite"
    fallback_model: str = "gemini-3.5-flash-lite"
    draft_when_hours_left: int = 24   # start drafting once a promise is this close to breaking
    undated_grace_days: int = 3       # "I'll send it over" with no date gets this long
    day_ends_at: int = 18             # "by Friday" means Friday 18:00 local time
    db: str = "pinky.db"
    owner_addresses: list = field(default_factory=list)

    @property
    def tz(self):
        return ZoneInfo(self.timezone)

    def now(self):
        return datetime.now(self.tz)

    def is_owner(self, address: str) -> bool:
        mine = [a.lower() for a in [self.inbox, *self.owner_addresses] if a]
        return any(a in address.lower() for a in mine)


def load(path=None) -> Config:
    path = Path(path or os.environ.get("PINKY_CONFIG", "pinky.json"))
    return Config(**json.loads(path.read_text("utf8"))) if path.exists() else Config()
