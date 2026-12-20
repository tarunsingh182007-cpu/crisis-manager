"""Feasible scheduling plus ordered disruption handling.

Guarantees enforced here:
  * venue capacity >= expected attendees
  * minimum staffing per event (no volunteer double-booked in overlapping slots)
  * no two events in the same venue with overlapping slots
  * completed events are locked and never moved or cancelled
  * total spend stays within the (possibly revised) budget
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .model import Assignment, Config, Event, Plan, Venue


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _minutes(clock: str) -> int:
    hours, mins = clock.strip().split(":")
    return int(hours) * 60 + int(mins)


def _slot_ranges(slot: str) -> list[tuple[int, int]]:
    ranges = []
    for part in slot.split(","):
        start, end = part.split("-")
        ranges.append((_minutes(start), _minutes(end)))
    return ranges


def _slots_overlap(a: str, b: str) -> bool:
    return any(
        s1 < e2 and s2 < e1
        for s1, e1 in _slot_ranges(a)
        for s2, e2 in _slot_ranges(b)
    )


def _spend(plan: Plan) -> int:
    return sum(a.cost for a in plan.assignments.values() if a.status in ("completed", "scheduled"))


def _log(
    plan: Plan,
    update: str,
    action: str,
    event_id: str | None = None,
    before: Any = None,
    after: Any = None,
    reason: str = "",
) -> None:
    plan.change_log.append(
        {
            "update": update,
            "action": action,
            "event_id": event_id,
            "before": before,
            "after": after,
            "reason": reason,
        }
    )


def _venue_conflict(cfg: Config, plan: Plan, venue_id: str, slot: str, exclude: str | None = None) -> bool:
    for event_id, a in plan.assignments.items():
        if event_id == exclude or a.status not in ("completed", "scheduled"):
            continue
        if a.venue_id == venue_id and _slots_overlap(slot, cfg.event(event_id).slot):
            return True
    return False


def _assign_staff(cfg: Config, event: Event, plan: Plan) -> list[str]:
    busy: set[str] = set()
    for event_id, a in plan.assignments.items():
        if event_id == event.id or a.status not in ("completed", "scheduled"):
            continue
        if _slots_overlap(event.slot, cfg.event(event_id).slot):
            busy.update(a.staff)

    pool = [v for v in cfg.volunteers if v.id not in busy]
    if event.required_skill:
        skilled = [v for v in pool if event.required_skill in v.skills]
        chosen = skilled[: event.min_staff]
        if len(chosen) < event.min_staff:
            rest = [v for v in pool if v not in chosen]
            chosen += rest[: event.min_staff - len(chosen)]
    else:
        chosen = pool[: event.min_staff]

    return [v.id for v in chosen] if len(chosen) >= event.min_staff else []


def _candidate_venues(cfg: Config, plan: Plan, event: Event) -> list[Venue]:
    candidates = [
        v
        for v in cfg.venues
        if not v.withdrawn
        and v.capacity >= event.attendees
        and (not v.allowed_slots or event.slot in v.allowed_slots)
        and not _venue_conflict(cfg, plan, v.id, event.slot, exclude=event.id)
    ]

    def key(v: Venue) -> tuple[int, int, int]:
        pref = (
            event.preferred_venue_ids.index(v.id)
            if v.id in event.preferred_venue_ids
            else len(event.preferred_venue_ids) + 1
        )
        return pref, v.cost, v.capacity

    return sorted(candidates, key=key)


def _place_event(cfg: Config, plan: Plan, event: Event, affordable_only: bool = True) -> Assignment:
    """Choose the best affordable venue and staff for an event."""
    staff = _assign_staff(cfg, event, plan)
    if not staff:
        a = Assignment(event.id, None, event.slot, [], event.speaker_id, "unassigned", 0,
                       "not enough volunteers for minimum staffing")
        plan.assignments[event.id] = a
        return a

    for venue in _candidate_venues(cfg, plan, event):
        if affordable_only and _spend(plan) + venue.cost > plan.budget:
            continue
        speaker = event.speaker_id
        if speaker and (cfg.speaker(speaker) is None or not cfg.speaker(speaker).active):
            speaker = None
        a = Assignment(
            event_id=event.id,
            venue_id=venue.id,
            slot=event.slot,
            staff=staff,
            speaker_id=speaker,
            status="scheduled",
            cost=venue.cost,
            reason=f"assigned to {venue.name} (cap {venue.capacity})",
        )
        plan.assignments[event.id] = a
        return a

    a = Assignment(event.id, None, event.slot, staff, event.speaker_id, "unassigned", 0,
                   "no affordable venue with enough capacity")
    plan.assignments[event.id] = a
    return a


# --------------------------------------------------------------------------- #
# initial plan + updates
# --------------------------------------------------------------------------- #
def build_initial_plan(cfg: Config) -> Plan:
    plan = Plan(budget=cfg.budget)

    completed = [e for e in cfg.events if e.completed]
    upcoming = [e for e in cfg.events if not e.completed]
    upcoming.sort(key=lambda e: (e.priority, _slot_ranges(e.slot)[0][0], -e.attendees))

    for event in completed:
        venue = cfg.venue(event.fixed_venue_id)
        staff = _assign_staff(cfg, event, plan) or [
            v.id for v in cfg.volunteers[: event.min_staff]
        ]
        a = Assignment(
            event_id=event.id,
            venue_id=venue.id if venue else event.fixed_venue_id,
            slot=event.slot,
            staff=staff,
            speaker_id=event.speaker_id,
            status="completed" if venue else "unassigned",
            cost=venue.cost if venue else 0,
            reason="completed event - locked, never revised",
        )
        plan.assignments[event.id] = a

    for event in upcoming:
        _place_event(cfg, plan, event)

    return plan


def apply_updates(cfg: Config, plan: Plan) -> Plan:
    handlers = {
        "speaker_cancel": _speaker_cancel,
        "venue_withdraw": _venue_withdraw,
        "budget_cut": _budget_cut,
    }
    for update in cfg.updates:
        handler = handlers.get(update.get("kind", ""))
        if handler is None:
            _log(plan, update.get("kind", "unknown"), "ignored", reason="unknown update kind")
            continue
        handler(cfg, plan, update)
    return plan


def _speaker_cancel(cfg: Config, plan: Plan, update: dict[str, Any]) -> None:
    speaker_id = update["speaker_id"]
    replacement = update.get("replacement_speaker_id")
    speaker = cfg.speaker(speaker_id)
    if speaker:
        speaker.active = False

    for event in cfg.events:
        a = plan.assignments.get(event.id)
        if not a or a.speaker_id != speaker_id:
            continue
        if event.completed or a.status == "completed":
            _log(plan, "speaker_cancel", "kept_completed", event.id,
                 before=speaker_id, after=speaker_id,
                 reason="completed events remain fixed")
            continue

        if replacement and cfg.speaker(replacement) and cfg.speaker(replacement).active:
            a.speaker_id = replacement
            a.reason = f"speaker {speaker_id} cancelled; replaced by {replacement}"
            _log(plan, "speaker_cancel", "speaker_replaced", event.id,
                 before=speaker_id, after=replacement, reason=a.reason)
        else:
            a.status = "cancelled"
            a.cost = 0
            a.venue_id = None
            a.staff = []
            a.reason = f"speaker {speaker_id} cancelled; no replacement available"
            _log(plan, "speaker_cancel", "event_cancelled", event.id,
                 before="scheduled", after="cancelled", reason=a.reason)


def _venue_withdraw(cfg: Config, plan: Plan, update: dict[str, Any]) -> None:
    withdrawn = update.get("venue_ids", [])
    if isinstance(withdrawn, str):
        withdrawn = [withdrawn]
    for venue_id in withdrawn:
        venue = cfg.venue(venue_id)
        if venue:
            venue.withdrawn = True

    upcoming = sorted(
        (e for e in cfg.events if not e.completed),
        key=lambda e: (e.priority, _slot_ranges(e.slot)[0][0]),
    )
    for event in upcoming:
        a = plan.assignments.get(event.id)
        if not a or a.venue_id not in withdrawn:
            continue
        if a.status not in ("scheduled", "unassigned"):
            continue

        old_venue, old_cost, old_status = a.venue_id, a.cost, a.status
        a.venue_id = None  # free the old cost/capacity before re-placing
        a.cost = 0
        new = _place_event(cfg, plan, event)
        _log(
            plan,
            "venue_withdraw",
            "venue_reassigned" if new.status == "scheduled" else "event_unassigned",
            event.id,
            before={"venue": old_venue, "cost": old_cost, "status": old_status},
            after={"venue": new.venue_id, "cost": new.cost, "status": new.status},
            reason=f"venue(s) {', '.join(withdrawn)} withdrew; re-planned upcoming event",
        )


def _budget_cut(cfg: Config, plan: Plan, update: dict[str, Any]) -> None:
    old_budget = plan.budget
    new_budget = update.get("new_budget")
    if new_budget is None:
        drop = float(update.get("drop_pct", 0))
        new_budget = round(old_budget * (1 - drop / 100))
    plan.budget = int(new_budget)
    _log(plan, "budget_cut", "budget_revised",
         before=old_budget, after=plan.budget,
         reason=f"revised budget after {update.get('drop_pct', '?')}% cut")

    if _spend(plan) <= plan.budget:
        return

    # 1) Prefer cost-saving venue moves (keep every event if possible).
    moves: list[tuple[int, Event, Assignment, Venue]] = []
    upcoming = [e for e in cfg.events if not e.completed]
    for event in upcoming:
        a = plan.assignments.get(event.id)
        if not a or a.status != "scheduled":
            continue
        for venue in _candidate_venues(cfg, plan, event):
            if venue.cost < a.cost and _spend(plan) - a.cost + venue.cost <= plan.budget:
                moves.append((a.cost - venue.cost, event, a, venue))

    for saving, event, a, venue in sorted(moves, key=lambda m: -m[0]):
        if _spend(plan) <= plan.budget:
            break
        if _venue_conflict(cfg, plan, venue.id, event.slot, exclude=event.id):
            continue
        old_venue, old_cost = a.venue_id, a.cost
        a.venue_id = venue.id
        a.cost = venue.cost
        a.reason = f"budget cut: moved {old_venue} -> {venue.id} (saves {saving})"
        _log(plan, "budget_cut", "venue_downgraded", event.id,
             before={"venue": old_venue, "cost": old_cost},
             after={"venue": venue.id, "cost": venue.cost}, reason=a.reason)

    # 2) Still over budget: drop the lowest-priority upcoming events.
    if _spend(plan) > plan.budget:
        for event in sorted(upcoming, key=lambda e: (-e.priority, e.id)):
            if _spend(plan) <= plan.budget:
                break
            a = plan.assignments.get(event.id)
            if not a or a.status != "scheduled":
                continue
            old_venue, old_cost = a.venue_id, a.cost
            a.status = "cancelled"
            a.venue_id = None
            a.cost = 0
            a.staff = []
            a.reason = "budget cut: cancelled to fit revised budget"
            _log(plan, "budget_cut", "event_cancelled", event.id,
                 before={"venue": old_venue, "cost": old_cost, "status": "scheduled"},
                 after={"status": "cancelled"}, reason=a.reason)


# --------------------------------------------------------------------------- #
# validation / reporting
# --------------------------------------------------------------------------- #
def validate_plan(cfg: Config, plan: Plan) -> list[str]:
    errors: list[str] = []
    for event_id, a in plan.assignments.items():
        event = cfg.event(event_id)
        if a.status not in ("completed", "scheduled"):
            continue
        venue = cfg.venue(a.venue_id)
        if venue is None:
            errors.append(f"{event_id}: no venue assigned")
            continue
        if venue.withdrawn:
            errors.append(f"{event_id}: uses withdrawn venue {venue.id}")
        if venue.capacity < event.attendees:
            errors.append(f"{event_id}: {venue.id} cap {venue.capacity} < {event.attendees}")
        if len(a.staff) < event.min_staff:
            errors.append(f"{event_id}: {len(a.staff)} staff < min {event.min_staff}")
        if len(set(a.staff)) != len(a.staff):
            errors.append(f"{event_id}: duplicate volunteers")

    # venue + volunteer conflicts
    for i, (id1, a1) in enumerate(plan.assignments.items()):
        if a1.status not in ("completed", "scheduled"):
            continue
        for id2, a2 in list(plan.assignments.items())[i + 1:]:
            if a2.status not in ("completed", "scheduled"):
                continue
            if not _slots_overlap(cfg.event(id1).slot, cfg.event(id2).slot):
                continue
            if a1.venue_id == a2.venue_id:
                errors.append(f"{id1}/{id2}: venue {a1.venue_id} double-booked")
            shared = set(a1.staff) & set(a2.staff)
            if shared:
                errors.append(f"{id1}/{id2}: volunteers double-booked: {sorted(shared)}")

    if _spend(plan) > plan.budget:
        errors.append(f"spend {_spend(plan)} exceeds budget {plan.budget}")
    return errors


def summarize(cfg: Config, plan: Plan) -> dict[str, Any]:
    spend = _spend(plan)
    statuses = [a.status for a in plan.assignments.values()]
    return {
        "festival_attendees": cfg.festival_attendees,
        "volunteers_total": cfg.total_volunteers,
        "budget": plan.budget,
        "total_spend": spend,
        "remaining_funds": plan.budget - spend,
        "counts": {
            "completed": statuses.count("completed"),
            "scheduled": statuses.count("scheduled"),
            "cancelled": statuses.count("cancelled"),
            "unassigned": statuses.count("unassigned"),
        },
        "assignments": {k: asdict(v) for k, v in plan.assignments.items()},
        "change_log": plan.change_log,
        "validation_errors": validate_plan(cfg, plan),
    }


def run(cfg: Config) -> tuple[Plan, dict[str, Any]]:
    plan = build_initial_plan(cfg)
    apply_updates(cfg, plan)
    return plan, summarize(cfg, plan)
