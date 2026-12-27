"""Check what a search log allows you to say. Run before writing "not found" or "missing"."""

import argparse
import json
from pathlib import Path
import re
import sys

READ_FOR = ("surname", "given", "role")
OUTCOMES = ("unassessed", "no_match", "candidate", "match")
MAX_PAGES = 100_000  # Bound expansion per unit, not the archive's image identifiers.


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pages(value, label):
    """Read "1-31, 40" as a set of positive page numbers."""
    require(isinstance(value, str), f"{label}: use text such as 1-31,40")
    result = set()
    for part in filter(None, (s.strip() for s in value.split(","))):
        match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", part)
        require(match, f"{label}: cannot read {part!r}")
        first, last = int(match[1]), int(match[2] or match[1])
        require(1 <= first <= last, f"{label}: invalid range {part!r}")
        require(last - first + 1 <= MAX_PAGES, f"{label}: split the range into smaller units")
        result.update(range(first, last + 1))
        require(len(result) <= MAX_PAGES, f"{label}: split the range into smaller units")
    return result


def ranges(numbers):
    groups = []
    for n in sorted(numbers):
        if groups and n == groups[-1][1] + 1:
            groups[-1][1] = n
        else:
            groups.append([n, n])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in groups)


def count(row, key, label):
    value = row.get(key)
    require(value is None or type(value) is int and value >= 0, f"{label}: {key} must be a count")
    return value


def check_unit(unit):
    label = unit["id"]
    total = pages(unit["pages"], label)
    require(total, f"{label}: no pages")
    seen, legible, named = (pages(unit.get(k, ""), label) for k in ("seen", "legible", "identified"))
    require(seen <= total and legible <= seen and named <= total,
            f"{label}: legible pages must be seen, and all pages must belong to the unit")
    looked = unit.get("read_for", [])
    require(isinstance(looked, list) and set(looked) <= set(READ_FOR), f"{label}: invalid read_for")
    outcome = unit.get("outcome", "unassessed")
    require(outcome in OUTCOMES, f"{label}: invalid outcome")
    limits = []
    if total - seen:
        limits.append(f"לא נצפו עמודים {ranges(total - seen)}")
    if seen - legible:
        limits.append(f"נצפו ולא נקראו עמודים {ranges(seen - legible)}")
    missing = [name for name in READ_FOR if name not in looked]
    if missing:
        words = {"surname": "שם משפחה", "given": "שם פרטי בלבד", "role": "תפקיד או קרבה"}
        limits.append("לא נקרא לפי " + ", ".join(words[m] for m in missing))
    result = {"id": label, "seen": f"{len(seen)}/{len(total)}", "limits": limits,
              "outcome": outcome, "may_say_page_missing": legible == named == total}
    # A lost sheet is often misplaced among pages nobody has labelled yet.
    if total - named:
        result["identify_first"] = ranges(total - named)
    checked, found = count(unit, "machine_checked", label), count(unit, "machine_found", label)
    if checked or found:
        require(checked and found is not None and found <= checked,
                f"{label}: machine_found needs a larger machine_checked")
        result["machine_reading_found"] = f"{found}/{checked}"
        if found < checked:
            limits.append(f"הקריאה הממוחשבת החמיצה {checked - found} מתוך {checked} שמות ידועים")
    result["coverage_complete"] = not limits
    result["may_say_absent"] = not limits and outcome == "no_match"
    scope = f"נקראו עמודים {ranges(legible)} של {label}" if legible else f"{label} טרם נקרא במלואו"
    finding = {"candidate": "תועד מועמד לבדיקה", "match": "תועדה התאמה ביומן",
               "unassessed": "טרם נקבעה תוצאה לכל הטווח",
               "no_match": ("בקריאה זו לא נמצאה התאמה בטווח שנבדק"
                            if result["may_say_absent"] else "אין כיסוי למסקנה על כל הטווח")}
    result["wording"] = ". ".join([scope, finding[outcome], *limits])
    return result


def check_query(row):
    label = f"{row['where']}: {row['typed']}"
    total, read = count(row, "total", label), count(row, "read", label)
    require(row.get("mode") in ("exact", "phonetic", "wildcard", "unknown"), f"{label}: invalid mode")
    require(total is not None and read is not None and read <= total, f"{label}: read exceeds total")
    control = row.get("control")
    require(control is None or isinstance(control, dict) and isinstance(control.get("typed"), str)
            and type(control.get("found")) is bool, f"{label}: control needs typed and found")
    if control and not control["found"]:
        state, wording = "tool_failed", "הבקרה הידועה לא נמצאה. התוצאה אינה אומרת דבר על המאגר"
    elif read < total:
        state, wording = "partial", f"נקראו {read} מתוך {total} תוצאות"
    elif total:
        state, wording = "read", f"נקראו כל {total} התוצאות"
    elif not control:
        state, wording = "unverified_zero", "אפס תוצאות בלי בקרה. יש לחפש קודם רשומה שידוע שקיימת שם"
    else:
        state, wording = "zero_for_this_query", f"אין תוצאה לצורה {row['typed']} בחיפוש {row['mode']}"
    return {"where": row["where"], "typed": row["typed"], "mode": row["mode"],
            "state": state, "wording": wording}


def audit(log):
    units, queries = log.get("units", []), log.get("queries", [])
    require(isinstance(units, list) and isinstance(queries, list) and units + queries,
            "supply units, queries or both")
    ids = [u["id"] for u in units]
    require(len(ids) == len(set(ids)), "duplicate unit id")
    results = [check_query(q) for q in queries]
    forms = {}
    for q in queries:
        forms.setdefault(q["where"], set()).add(q["typed"].casefold())
    return {"question": log["question"], "units": [check_unit(u) for u in units],
            "queries": results,
            "spellings_tried": {where: len(f) for where, f in forms.items()},
            "never_say": "נבדק בכל איות" if queries else None}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log", type=Path)
    args = ap.parse_args()
    try:
        result = audit(json.loads(args.log.read_text("utf-8-sig")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        ap.error(f"invalid search log: {exc}")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
