"""Save one result per page image and report where to resume. Append-only and local."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import coverage

STATUS = ("read", "partial", "unreadable", "blocked", "skimmed", "duplicate")
# Status values that leave the expected page itself unseen.
UNSEEN = ("blocked", "duplicate")
BATCH = 10


def entries(path):
    """Never repair a damaged log silently. Name the line so a person can check the image."""
    result = []
    if path.exists():
        for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
            try:
                row = json.loads(line)
                coverage.require(row["status"] in STATUS and type(row["page"]) is int
                                 and row["page"] > 0, "bad entry")
                coverage.require(set(row["read_for"]) <= set(coverage.READ_FOR), "bad read_for")
                validate_outcome(row["status"], row.get("outcome", "unassessed"))
                result.append(row)
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"damaged log at line {number}. Keep a copy and recheck") from exc
    return result


def validate_outcome(status, outcome):
    coverage.require(outcome in coverage.OUTCOMES, "invalid outcome")
    coverage.require(outcome != "no_match" or status == "read", "no_match needs a full reading")
    coverage.require(status not in UNSEEN or outcome == "unassessed", "unseen page has no outcome")


def add(path, unit, page, status, note, read_for=(), what=None, outcome="unassessed"):
    coverage.require(unit.strip() and type(page) is int and page > 0 and note.strip(),
                     "supply unit, page and note")
    coverage.require(status in STATUS, "invalid status")
    validate_outcome(status, outcome)
    coverage.require(set(read_for) <= set(coverage.READ_FOR), "invalid read_for")
    coverage.require(status != "read" or read_for, "say what the page was read for")
    entries(path)
    row = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "unit": unit,
           "page": page, "status": status, "read_for": sorted(set(read_for)), "note": note,
           "outcome": outcome}
    if what:
        row["what"] = what
    with path.open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")


def longest_burst(rows, gap=2):
    """Count consecutive saves too close together for a page to be read in between."""
    longest, run, previous = 0, 0, None
    for row in rows:
        now = datetime.fromisoformat(row["time"])
        run = run + 1 if previous and (now - previous).total_seconds() <= gap else 1
        longest, previous = max(longest, run), now
    return longest


def summary(path, unit, expected):
    return summarize(entries(path), unit, expected)


def summarize(log, unit, expected):
    planned = coverage.pages(expected, unit)
    coverage.require(planned, "supply the pages the unit should contain")
    rows = [row for row in log if row["unit"] == unit]
    latest = {row["page"]: row for row in rows}
    coverage.require(set(latest) <= planned, "logged pages are outside the planned range")
    read = {p for p, r in latest.items() if r["status"] == "read"}
    seen = {p for p, r in latest.items() if r["status"] not in UNSEEN}
    labelled = {p for p in seen if latest[p].get("what", "").strip()}
    outcomes = {p: r.get("outcome", "unassessed") for p, r in latest.items()}
    by_outcome = {kind: coverage.ranges(p for p in latest if outcomes[p] == kind)
                  for kind in coverage.OUTCOMES}
    outcome = "unassessed"
    if by_outcome["match"]:
        outcome = "match"
    elif by_outcome["candidate"]:
        outcome = "candidate"
    elif read == planned and set(outcomes.values()) == {"no_match"}:
        outcome = "no_match"
    # A unit counts as read for a purpose only when every read page was read for it.
    purposes = [p for p in coverage.READ_FOR if read and all(p in latest[n]["read_for"] for n in read)]
    entry = {"id": unit, "pages": expected, "seen": coverage.ranges(seen),
             "legible": coverage.ranges(read), "identified": coverage.ranges(labelled),
             "read_for": purposes, "outcome": outcome}
    waiting = sorted(set(latest) - read)
    missing = sorted(planned - set(latest))
    burst = longest_burst(rows)
    return {"unit": unit, "next": (missing or waiting or [None])[0],
            "never_opened": coverage.ranges(missing),
            "open_again": [{"page": p, "status": latest[p]["status"], "note": latest[p]["note"]}
                           for p in waiting],
            "warning": f"{burst} pages were logged at once. Recheck a sample against the images"
                       if burst > BATCH else None,
            "pages_by_outcome": by_outcome,
            "missed_on_read_pages": {k: coverage.ranges(p for p in read if k not in latest[p]["read_for"])
                                     for k in coverage.READ_FOR if k not in purposes and read},
            "coverage_entry": entry, "result": coverage.check_unit(entry)}


def audit_plan(path, plan):
    """Use the declared scope, even when some expected images have no log entry."""
    coverage.require(path.is_file(), "scan log not found")
    log = entries(path)
    coverage.require(plan.get("units"), "the plan needs units with id and pages")
    units, progress = [], []
    for spec in plan["units"]:
        coverage.require(set(spec) <= {"id", "pages", "machine_checked", "machine_found"},
                         "use id, pages and optional machine counts only. Reading comes from the log")
        state = summarize(log, spec["id"], spec["pages"])
        units.append({**spec, **state.pop("coverage_entry")})
        state.pop("result")
        progress.append(state)
    planned, outside = {u["id"] for u in units}, {}
    for row in log:
        if row["unit"] not in planned:
            outside.setdefault(row["unit"], {})[row["page"]] = row.get("outcome", "unassessed")
    # A finding outside the plan, or a unit name typed differently, must not disappear.
    return {**coverage.audit({**plan, "units": units}), "progress": progress,
            "logged_outside_plan": [
                {"unit": unit, "pages": coverage.ranges(found),
                 "findings": coverage.ranges(p for p, o in found.items() if o in ("candidate", "match"))}
                for unit, found in outside.items()]}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log", type=Path, help="private JSONL file outside the skill")
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--unit")
    scope.add_argument("--plan", type=Path, help="audit units in a JSON plan against this JSONL log")
    ap.add_argument("--pages", help="planned pages such as 1-132. Prints the summary")
    ap.add_argument("--page", type=int, help="page to record")
    ap.add_argument("--status", choices=STATUS)
    ap.add_argument("--outcome", choices=coverage.OUTCOMES)
    ap.add_argument("--note", default="")
    ap.add_argument("--read-for", default="", help="surname,given,role")
    ap.add_argument("--what", help="what the page is, its date and letter range")
    args = ap.parse_args()
    try:
        if args.page is None and any((args.status, args.note, args.read_for, args.what, args.outcome)):
            ap.error("recording an observation requires --page")
        if args.plan:
            coverage.require(args.page is None and args.pages is None, "use the page ranges in the plan")
            result = audit_plan(args.log, json.loads(args.plan.read_text("utf-8-sig")))
        elif args.page is not None:
            coverage.require(args.status, "supply --status")
            if args.pages:
                coverage.require(args.page in coverage.pages(args.pages, args.unit),
                                 "page is outside the planned range")
            purposes = [s.strip() for s in args.read_for.split(",") if s.strip()]
            add(args.log, args.unit, args.page, args.status, args.note, purposes, args.what,
                args.outcome or "unassessed")
            result = {"saved": args.page}
        if args.pages and not args.plan:
            result = summary(args.log, args.unit, args.pages)
        elif not args.plan and args.page is None:
            ap.error("supply --page or --pages")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        ap.error(str(exc))
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
