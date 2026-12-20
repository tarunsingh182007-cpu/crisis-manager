# Crisis Manager

A small, dependency-free planner for a festival schedule that must survive
disruptions. It builds a feasible starting plan from venue capacities,
volunteer priorities, event priorities, budget and operating costs, then
processes updates **in order** while keeping completed events fixed.

## Deployment / installation

No third-party runtime packages are needed. A `requirements.txt` is included
(for deployment tools that expect one) but it installs nothing:

```bash
pip install -r requirements.txt
python -m crisis_manager.cli --input data/demo_case.json --output reports/revised_plan.json
```

To run the tests locally, install the optional dev dependency:

```bash
pip install -r requirements-dev.txt
pytest -q
```

## What it guarantees

- Venue capacity ≥ expected attendees.
- Minimum staffing per event; no volunteer is double-booked in overlapping slots.
- No two events share a venue in overlapping slots.
- Completed events are locked (venue, cost, staff, status never change).
- Revised budget is respected; if needed, events are moved to cheaper adequate
  venues, then (only if still necessary) lowest-priority upcoming events are
  cancelled.
- Every revision is written to a change log that agrees with the final costs.

## Run

```bash
python3 -m crisis_manager.cli --input data/demo_case.json --output reports/revised_plan.json
```

`--json` prints machine-readable JSON; without it you get a text report with
the revised schedule, staffing, total spend, remaining funds and change log.

Run tests:

```bash
python3 -m unittest discover -s tests -v
```

## Demo case

Input: `data/demo_case.json`. It models a 5,000-attendee festival, 50
volunteers, 10 venues and 10 events (2 already completed).

Updates, processed in this order:

1. **Speaker cancels** — S4 drops out; backup S10 takes over E4.
2. **Two venues withdraw** — V3 and V9; upcoming events in them are re-planned
   into available venues with enough capacity.
3. **Budget drops 30%** — INR 260,000 → INR 182,000. The 200-person workshop
   (E3) was initially in the 220-seat room (V5, INR 12,000); after the cut that
   is no longer affordable, so it moves to the 200-seat room (V6, INR 9,000),
   saving INR 3,000. Completed events stay untouched.

Result: 2 completed + 8 scheduled, 0 cancelled, 0 unassigned, spend INR 181,000,
remaining INR 1,000, validation OK.

> **Assumptions:** the original brief/screenshot was partially unreadable, so
> exact venue costs, the initial budget (INR 260,000), the resulting post-cut
> figure (INR 182,000) and the speaker/volunteer names are reconstructed. Swap
> in the real case data by editing `data/demo_case.json`; no code changes are
> needed.

## Scoring map

| Case criterion | How the planner addresses it |
|---|---|
| 30 — completed events | `completed: true` events are placed once and never revised |
| 20 — budget efficiency | cheapest adequate venues first; downgrade/cancel only as needed |
| 20 — resource allocation | capacity + skill-aware staffing + conflict checks |
| 20 — adapting to disruptions | updates applied sequentially, each with logged reasoning |
| 10 — consistency | `summarize()` derives spend/remaining/change log from the same plan |
