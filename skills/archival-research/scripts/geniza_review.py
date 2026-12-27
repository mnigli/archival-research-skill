"""Review paired Geniza Engine readings locally. Two views share a single origin."""

import argparse
import difflib
import hashlib
import json
from pathlib import Path
import re
import sys


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def differences(a, b, radius):
    for op, i, j, k, l in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue

        def span(text, start, end):
            return {"before": text[max(start - radius, 0):start], "reading": text[start:end],
                    "after": text[end:end + radius]}

        yield {"offsets": [i, j, k, l], "source": span(a, i, j), "clean": span(b, k, l)}


def review(path, include_all=False, radius=12, original=None, require_views=False):
    obj = json.loads(path.read_text("utf-8-sig"))
    if obj.get("state") != "ok":
        raise ValueError("expected a completed Geniza Engine paired reading (state=ok)")
    if not 0 <= radius <= 200:
        raise ValueError("context must be between 0 and 200")
    meta = obj["input"]
    sha = meta["sha256"]
    if not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("expected original image SHA-256")
    if original is not None and digest(original) != sha:
        raise ValueError("original image differs from reading input")
    checked = {}
    for view in ("source", "clean"):
        image = path.with_name(view + ".png")
        if not image.is_file():
            if require_views:
                raise ValueError(f"missing {image.name}")
            checked[view] = "missing"
        elif digest(image) != meta["inputs"][view]:
            raise ValueError(f"{image.name} differs from reading input")
        else:
            checked[view] = "verified"

    lines = obj["lines"]
    if not isinstance(lines, list) or not lines:
        raise ValueError("no lines, inspect segmentation")
    results = []
    count = 0
    for n, row in enumerate(lines, 1):
        left, right = row["source"], row["clean"]
        if not isinstance(left, str) or not isinstance(right, str):
            raise ValueError(f"line {n}: expected two strings")
        diffs = list(differences(left, right, radius))
        if "changes" in row and row["changes"] != [d["offsets"] for d in diffs]:
            raise ValueError(f"line {n}: supplied offsets disagree with the paired strings")
        count += bool(diffs)
        if diffs or include_all:
            results.append({
                "line": n, "baseline": row.get("baseline"),
                "inspect_lines": list(range(max(1, n - 1), min(len(lines), n + 1) + 1)),
                "differences": diffs,
                **{key: row.get(key) for key in
                   ("source", "clean", "source_confidence", "clean_confidence")}
            })
    return {"status": "manual_review_only", "origin_sha256": sha,
            "original_checked": original is not None, "views_checked": checked,
            "model": obj.get("model"), "version": meta.get("version"),
            "lines_total": len(lines), "lines_with_differences": count, "review": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_json", type=Path)
    parser.add_argument("--all", action="store_true", help="include lines that agree")
    parser.add_argument("--context", type=int, default=12, help="characters either side")
    parser.add_argument("--original", type=Path, help="check original photo against input SHA-256")
    parser.add_argument("--require-views", action="store_true", help="require both PNG files")
    args = parser.parse_args()
    try:
        report = review(args.output_json, args.all, args.context, args.original, args.require_views)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(f"cannot review reading: {exc}")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
