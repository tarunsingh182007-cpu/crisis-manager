"""Unit tests for the crisis manager (stdlib unittest)."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crisis_manager.model import Event, Speaker, load_config  # noqa: E402
from crisis_manager.planner import (  # noqa: E402
    apply_updates,
    build_initial_plan,
    run,
    summarize,
    validate_plan,
)

DEMO = ROOT / "data" / "demo_case.json"


class PlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config(DEMO)

    def test_demo_plan_is_valid_and_consistent(self) -> None:
        plan, summary = run(self.cfg)
        self.assertEqual(validate_plan(self.cfg, plan), [])
        self.assertEqual(summary["total_spend"] + summary["remaining_funds"], summary["budget"])
        self.assertGreaterEqual(summary["remaining_funds"], 0)
        self.assertEqual(summary["counts"]["completed"], 2)
        self.assertEqual(summary["counts"]["cancelled"], 0)
        self.assertEqual(summary["counts"]["unassigned"], 0)

    def test_completed_events_never_move(self) -> None:
        initial = build_initial_plan(self.cfg)
        before = {e: (a.venue_id, a.cost, a.status) for e, a in initial.assignments.items()
                  if self.cfg.event(e).completed}
        apply_updates(self.cfg, initial)
        after = {e: (a.venue_id, a.cost, a.status) for e, a in initial.assignments.items()
                 if self.cfg.event(e).completed}
        self.assertEqual(before, after)

    def test_speaker_cancel_with_replacement(self) -> None:
        plan = build_initial_plan(self.cfg)
        apply_updates(self.cfg, plan)
        self.assertEqual(plan.assignments["E4"].speaker_id, "S10")
        self.assertEqual(plan.assignments["E4"].status, "scheduled")
        self.assertTrue(any(c["action"] == "speaker_replaced" and c["event_id"] == "E4"
                            for c in plan.change_log))

    def test_speaker_cancel_without_replacement_cancels_upcoming_only(self) -> None:
        cfg = load_config(DEMO)
        cfg.updates = [{"kind": "speaker_cancel", "speaker_id": "S4"}]
        plan = build_initial_plan(cfg)
        apply_updates(cfg, plan)
        self.assertEqual(plan.assignments["E4"].status, "cancelled")
        self.assertEqual(plan.assignments["E1"].status, "completed")  # S1, not affected

    def test_venue_withdraw_reassigns_upcoming_events(self) -> None:
        cfg = load_config(DEMO)
        cfg.updates = [{"kind": "venue_withdraw", "venue_ids": ["V3", "V9"]}]
        plan = build_initial_plan(cfg)
        apply_updates(cfg, plan)
        self.assertNotIn(plan.assignments["E7"].venue_id, {"V3", "V9"})
        self.assertNotIn(plan.assignments["E8"].venue_id, {"V3", "V9"})
        self.assertEqual(validate_plan(cfg, plan), [])

    def test_budget_cut_moves_220_seat_workshop_to_200_seat_room(self) -> None:
        cfg = load_config(DEMO)
        plan = build_initial_plan(cfg)
        self.assertEqual(plan.assignments["E3"].venue_id, "V5")  # 220-seat initially
        apply_updates(cfg, plan)  # speaker cancel -> venue withdraw -> budget cut
        self.assertEqual(plan.budget, 182000)
        self.assertEqual(plan.assignments["E3"].venue_id, "V6")  # 200-seat after cut
        self.assertLessEqual(summarize(cfg, plan)["total_spend"], cfg.budget)
        self.assertTrue(any(c["action"] == "venue_downgraded" and c["event_id"] == "E3"
                            for c in plan.change_log))

    def test_capacity_and_staffing_enforced(self) -> None:
        cfg = load_config(DEMO)
        # A venue too small and too few staff must never be chosen.
        cfg.venues = [v for v in cfg.venues if v.id != "V1"]
        cfg.events = [e for e in cfg.events if e.id not in ("E1", "E9")]
        cfg.events.append(Event(
            id="E11", name="Huge", priority=1, attendees=5000,
            slot="18:00-19:00", min_staff=2,
        ))
        plan = build_initial_plan(cfg)
        self.assertEqual(plan.assignments["E11"].status, "unassigned")
        self.assertEqual(validate_plan(cfg, plan), [])

    def test_change_log_matches_final_numbers(self) -> None:
        cfg = load_config(DEMO)
        _, summary = run(cfg)
        budget_entries = [c for c in summary["change_log"] if c["action"] == "budget_revised"]
        self.assertEqual(len(budget_entries), 1)
        self.assertEqual(budget_entries[0]["after"], summary["budget"])
        self.assertEqual(summary["validation_errors"], [])

    def test_json_io_roundtrip(self) -> None:
        raw = json.loads(DEMO.read_text())
        self.assertEqual(raw["total_volunteers"], 50)
        self.assertEqual(len(raw["venues"]), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
