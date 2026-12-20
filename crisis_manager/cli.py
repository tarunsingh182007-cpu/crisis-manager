"""Command line entry point for the crisis manager."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .model import load_config
from .planner import run


def _human(summary: dict) -> str:
    lines = [
        "REVISED PLAN",
        f"Budget:        INR {summary['budget']:,}",
        f"Total spend:   INR {summary['total_spend']:,}",
        f"Remaining:     INR {summary['remaining_funds']:,}",
        "Events:        "
        + ", ".join(f"{k}={v}" for k, v in summary["counts"].items()),
    ]
    lines.append("")
    lines.append("Schedule:")
    for event_id, a in summary["assignments"].items():
        staff = ",".join(a["staff"]) or "-"
        cost = f"INR {a['cost']:,}" if a["cost"] else "-"
        lines.append(
            f"  {event_id:4s} {a['status']:11s} venue={a['venue_id'] or '-':4s} "
            f"slot={a['slot']:15s} staff={staff:30s} speaker={a['speaker_id'] or '-':4s} cost={cost}"
        )
    lines.append("")
    lines.append("Change log:")
    for c in summary["change_log"]:
        lines.append(
            f"  [{c['update']}] {c['action']} {c['event_id'] or ''}: "
            f"{c['before']} -> {c['after']} | {c['reason']}"
        )
    if summary["validation_errors"]:
        lines.append("")
        lines.append("VALIDATION ERRORS:")
        lines.extend(f"  - {e}" for e in summary["validation_errors"])
    else:
        lines.append("")
        lines.append("Validation: OK (capacity, staffing, conflicts, budget all satisfied)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crisis-manager")
    parser.add_argument("--input", default="data/demo_case.json", help="case JSON file")
    parser.add_argument("--output", help="write JSON summary to this file")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)

    cfg = load_config(Path(args.input))
    _, summary = run(cfg)

    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(_human(summary))
    return 0 if not summary["validation_errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
