"""Audit a small local archival case. Prints leads and sensitivity checks, never verdicts."""

import argparse
import calendar
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import re
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def words(value):
    return isinstance(value, str) and bool(value.strip())


def period(value):
    """Inclusive limits. A year alone never becomes a synthetic January birthday."""
    if value is None:
        return None
    if isinstance(value, list):
        require(len(value) == 2 and all(map(words, value)), "expected two date limits")
        start, end = period(value[0])[0], period(value[1])[1]
        require(start <= end, "reversed interval")
        return start, end
    require(words(value) and re.fullmatch(r"[0-9]{4}(-[0-9]{2}){0,2}", value),
            "use YYYY, YYYY-MM, YYYY-MM-DD or an interval")
    parts = list(map(int, value.split("-")))
    year = parts[0]
    if len(parts) == 1:
        return date(year, 1, 1), date(year, 12, 31)
    month = parts[1]
    if len(parts) == 2:
        return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    return date(*parts), date(*parts)


def roots_for(sources):
    """A null lineage is explicitly unresolved. Collapse derivations transitively."""
    visiting, roots = set(), {}

    def visit(s):
        require(s in sources, f"unknown source {s}")
        require(s not in visiting, f"source cycle at {s}")
        if s not in roots:
            visiting.add(s)
            entry = sources[s]
            require(words(s) and words(entry.get("locator")) and "parents" in entry,
                    f"missing locator or parents for {s}")
            parents = entry["parents"]
            require(parents is None or isinstance(parents, list), f"invalid parents for {s}")
            roots[s] = set().union(*(visit(p) for p in parents)) if parents else {s}
            visiting.remove(s)
        return roots[s]

    for source in sources:
        visit(source)
    return roots


def routes(records, focus, origins, limit):
    """Propose one- and two-link paths via exact, typed, preselected search keys."""
    index = defaultdict(list)
    for rid, rec in records.items():
        if rec["event"] in CHECKS:
            continue
        for field, value in rec.get("keys", {}).items():
            require(words(field) and words(value), f"{rid}: keys must be nonempty strings")
            index[(field, value)].append(rid)

    def edges(start):
        for field, value in records[start].get("keys", {}).items():
            pool = index[field, value]
            if len(pool) > limit:
                continue
            for other in pool:
                if other != start:
                    yield other, {"field": field, "value": value, "frequency": len(pool)}

    def path(ids, links):
        sets = [origins[i] for i in ids]
        repeated = sorted(r for r, n in Counter(r for rs in sets for r in rs).items() if n > 1)
        return {"records": ids, "via": links, "repeated_origins": repeated}

    paths = []
    for middle, link in edges(focus):
        paths.append(path([focus, middle], [link]))
        for end, next_link in edges(middle):
            if end != focus and link["field"] != next_link["field"]:
                paths.append(path([focus, middle, end], [link, next_link]))
    return {"review_only": paths, "frequency_cap": limit,
            "skipped_common_keys": [{"field": k, "value": v, "frequency": len(rs)}
                                    for (k, v), rs in index.items() if len(rs) > limit]}


def compare_order(spec, records):
    """Only bracket gaps with consecutive common anchors unique in both ordered lists."""
    field = spec["field"]
    left, right = spec["left"], spec["right"]
    require(words(field) and isinstance(left, list) and isinstance(right, list), "invalid series")
    require(len(set(left + right)) == len(left + right), "repeated record ID in alignment")

    def positions(ids):
        result = defaultdict(list)
        for i, rid in enumerate(ids):
            value = records[rid].get("keys", {}).get(field)
            if value:
                result[value].append(i)
        return result

    a, b = positions(left), positions(right)
    matched = a.keys() & b.keys()
    ambiguous = {k for k in matched if len(a[k]) != 1 or len(b[k]) != 1}
    distinct = matched - ambiguous
    order = [k for k in a if k in distinct]
    indices = [b[k][0] for k in order]
    gaps = []
    if len(order) < 2:
        status = "insufficient_unique_anchors"
    elif indices != sorted(indices):
        status = "order_conflict"
    else:
        status = "bracketed"
        for pre, post in zip(order, order[1:]):
            x = left[a[pre][0] + 1:a[post][0]]
            y = right[b[pre][0] + 1:b[post][0]]
            if x or y:
                gaps.append({"between": [pre, post], "left": x, "right": y})
    return {"field": field, "status": status, "shared_anchors": order,
            "ambiguous": sorted(ambiguous), "inspect_intervals": gaps}


COVERAGE = ("expected", "scope", "survival", "readable", "variants", "controls")
# A witness who says nothing. "baseline" means the same person did supply this detail for others.
SILENCE = ("asked", "access", "contact", "telling", "baseline")
CHECKS = {"absence": COVERAGE, "silence": SILENCE}


def alternatives(spec, records, origins, unknown):
    require(words(spec["claim"]) and words(spec["test"]), "missing hypothesis or test")
    groups = {"supports": [], "challenges": [], "lead": []}
    blocked, reused = {}, []
    found_by = spec.get("found_by", [])
    require(isinstance(found_by, list) and all(map(words, found_by)), "found_by must list fields")
    for item in spec["evidence"]:
        rid, stance = item["record"], item["stance"]
        require(stance in groups and words(item["why"]), f"{rid}: invalid stance or missing why")
        rec = records[rid]
        if rec["event"] in CHECKS:
            missing = [k for k in CHECKS[rec["event"]] if rec.get("checks", {}).get(k) is not True]
            if missing:
                blocked[rid] = missing
                stance = "lead"
        # The detail that selected a candidate cannot also confirm the candidate.
        fields = item.get("fields", [])
        require(isinstance(fields, list) and all(map(words, fields)), f"{rid}: invalid fields")
        if stance == "supports" and fields and set(fields) <= set(found_by):
            reused.append(rid)
            stance = "lead"
        groups[stance].append({"record": rid, "why": item["why"]})

    def origin_set(role):
        return {s for item in groups[role] for s in origins[item["record"]]}

    supporting, challenging = origin_set("supports"), origin_set("challenges")
    involved = supporting | challenging
    # Remove all copies and mixed derivations if they depend on the removed source.
    sensitivity = {}
    for root in sorted(involved):
        sensitivity[root] = {
            role: [i["record"] for i in groups[role]
                   if root not in origins[i["record"]] and not origins[i["record"]] & unknown]
            for role in ("supports", "challenges")
        }
    return {"claim": spec["claim"], "test": spec["test"], "evidence": groups,
            "blocked_absences": blocked, "used_only_to_find": reused,
            "unresolved_origins": sorted(involved & unknown),
            "origins_on_both_sides": sorted(supporting & challenging),
            "remaining_records_after_removing_origin": sensitivity}


def audit(case, limit=8):
    sources, records = case["sources"], case["records"]
    focus = case["focus"]
    require(words(case["question"]) and sources and records, "missing question, sources or records")
    require(limit >= 2 and focus in records and records[focus]["event"] not in CHECKS,
            "select an observed focus record and a frequency cap of at least 2")
    source_roots = roots_for(sources)
    unknown = {sid for sid, entry in sources.items() if entry["parents"] is None}
    origins, periods, citations = {}, {}, {}
    for rid, rec in records.items():
        sid = rec["source"]
        require(words(rid) and all(words(rec[k]) for k in ("at", "raw", "event")),
                f"{rid}: missing pinpoint, reading or event")
        require(isinstance(rec.get("keys", {}), dict), f"{rid}: keys must be an object")
        if rec["event"] in CHECKS:
            require(not rec.get("keys"), f"{rid}: absence cannot be a link or an anchor")
        origins[rid] = source_roots[sid]
        periods[rid] = period(rec.get("when"))
        citations[rid] = {"source": sid, "locator": sources[sid]["locator"], "at": rec["at"],
                          "event": rec["event"], "when": rec.get("when"),
                          "origins": sorted(origins[rid])}
    chronology = []
    for early, late in case.get("before", []):
        x, y = periods[early], periods[late]
        if not x or not y:
            state = "missing_date"
        elif x[0] > y[1]:
            state = "reversed"
        elif x[1] < y[0]:
            state = "ordered"
        else:
            state = "overlap_or_same_day"
        chronology.append({"expected_before": [early, late], "result": state})
    return {"question": case["question"], "focus": focus, "citations": citations,
            "unresolved_source_ids": sorted(unknown),
            "context": routes(records, focus, origins, limit),
            "chronology": chronology,
            "alignments": [compare_order(s, records) for s in case.get("series", [])],
            "hypotheses": [alternatives(h, records, origins, unknown)
                           for h in case.get("hypotheses", [])]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("--max-frequency", type=int, default=8)
    args = parser.parse_args()
    try:
        data = json.loads(args.case.read_text("utf-8-sig"), object_pairs_hook=unique_object)
        result = audit(data, args.max_frequency)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        parser.error(f"invalid case or reference: {exc}")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
