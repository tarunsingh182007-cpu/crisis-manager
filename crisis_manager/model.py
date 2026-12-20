"""Data model for the crisis-manager planner.

Standard library only.  The planner is driven entirely by a JSON config so the
case data (venues, volunteers, events, budget, updates) can be swapped without
changing code.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


def _subset(cls: type[T], raw: dict[str, Any]) -> T:
    """Build a dataclass from a dict, ignoring unknown keys (e.g. comments)."""
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in raw.items() if k in names})


@dataclass
class Venue:
    id: str
    name: str
    capacity: int
    cost: int
    allowed_slots: list[str] | None = None
    withdrawn: bool = False


@dataclass
class Speaker:
    id: str
    name: str
    active: bool = True


@dataclass
class Volunteer:
    id: str
    skills: list[str] = field(default_factory=list)


@dataclass
class Event:
    id: str
    name: str
    priority: int  # 1 = highest
    attendees: int
    slot: str  # e.g. "09:00-10:30"; comma-separated ranges supported
    min_staff: int
    speaker_id: str | None = None
    required_skill: str | None = None
    completed: bool = False
    fixed_venue_id: str | None = None  # used for completed events
    preferred_venue_ids: list[str] = field(default_factory=list)


@dataclass
class Config:
    festival_attendees: int
    total_volunteers: int
    budget: int
    venues: list[Venue]
    speakers: list[Speaker]
    volunteers: list[Volunteer]
    events: list[Event]
    updates: list[dict[str, Any]] = field(default_factory=list)

    def venue(self, venue_id: str | None) -> Venue | None:
        if not venue_id:
            return None
        return next((v for v in self.venues if v.id == venue_id), None)

    def event(self, event_id: str) -> Event:
        return next(e for e in self.events if e.id == event_id)

    def speaker(self, speaker_id: str | None) -> Speaker | None:
        if not speaker_id:
            return None
        return next((s for s in self.speakers if s.id == speaker_id), None)


@dataclass
class Assignment:
    event_id: str
    venue_id: str | None
    slot: str
    staff: list[str] = field(default_factory=list)
    speaker_id: str | None = None
    status: str = "unassigned"  # completed | scheduled | cancelled | unassigned
    cost: int = 0
    reason: str = ""


@dataclass
class Plan:
    budget: int
    assignments: dict[str, Assignment] = field(default_factory=dict)
    change_log: list[dict[str, Any]] = field(default_factory=list)


def load_config(path: str | Path) -> Config:
    """Load case data from JSON.

    If ``volunteers`` is omitted, ``total_volunteers`` generic volunteers are
    generated.  Explicit volunteers override generated ones with the same id.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))

    venues = [_subset(Venue, v) for v in raw.get("venues", [])]
    speakers = [_subset(Speaker, s) for s in raw.get("speakers", [])]
    events = [_subset(Event, e) for e in raw.get("events", [])]

    total = int(raw["total_volunteers"])
    volunteers = [Volunteer(id=f"VOL{i:03d}") for i in range(1, total + 1)]
    for v in raw.get("volunteers", []):
        item = _subset(Volunteer, v)
        existing = next((x for x in volunteers if x.id == item.id), None)
        if existing:
            existing.skills = item.skills
        else:
            volunteers.append(item)

    return Config(
        festival_attendees=int(raw["festival_attendees"]),
        total_volunteers=total,
        budget=int(raw["budget"]),
        venues=venues,
        speakers=speakers,
        volunteers=volunteers,
        events=events,
        updates=list(raw.get("updates", [])),
    )
