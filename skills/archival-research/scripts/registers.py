"""Map catalogue entries to physical forms and group verified pointers to original lists."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

from crosscheck import require, unique_object, words


def audit(data):
    forms = data["forms"]
    require(isinstance(forms, dict) and forms, "supply forms keyed by a local form ID")
    by_record, by_image, by_page = defaultdict(set), defaultdict(set), defaultdict(dict)
    similar = defaultdict(set)
    for form, row in forms.items():
        require(words(form) and isinstance(row, dict), "each form needs an ID and a row")
        unknown = set(row) - {"records", "images", "ref"}
        require(not unknown, f"{form}: unknown field {', '.join(sorted(unknown))}")
        for key, index in (("records", by_record), ("images", by_image)):
            ids = row[key]
            require(isinstance(ids, list) and ids and all(map(words, ids)),
                    f"{form}: supply {key} as a list of qualified identifiers")
            for identifier in ids:
                index[identifier].add(form)
        if "ref" in row:
            ref = row["ref"]
            require(isinstance(ref, dict) and set(ref) == {"series", "list", "page", "entry"}
                    and all(map(words, ref.values())), f"{form}: incomplete list reference")
            require(all(v == v.strip() for v in ref.values()), f"{form}: stray space in reference")
            # The same list number can recur in other districts, years or series.
            key = (ref["series"], ref["list"], ref["page"])
            by_page[key][form] = ref["entry"]
            similar[tuple(v.lstrip("0").casefold() for v in key)].add(key)

    def shared(index):
        return {k: sorted(v) for k, v in index.items() if len(v) > 1}

    targets = []
    for (series, number, page), pointers in sorted(by_page.items()):
        entries = defaultdict(set)
        for form, entry in pointers.items():
            entries[entry].add(form)
        targets.append({"series": series, "list": number, "page": page,
                        "entries_by_form": pointers, "repeated_entry": shared(entries)})
    return {
        "counts": {"records": len(by_record), "images": len(by_image), "forms": len(forms)},
        "records_with_several_forms": shared(by_record),
        "forms_under_several_records": shared({k: set(v["records"]) for k, v in forms.items()}),
        "images_with_several_forms": shared(by_image),
        "forms_on_several_images": shared({k: set(v["images"]) for k, v in forms.items()}),
        "pages_to_request_or_read": targets,
        "same_page_except_zeros_or_case": [[dict(zip(("series", "list", "page"), k))
                                            for k in sorted(v)]
                                           for v in similar.values() if len(v) > 1],
        "without_verified_reference": sorted(k for k, v in forms.items() if "ref" not in v),
        "limit": "המיפוי תלוי בזיהוי הטפסים בידי הקורא. הפניה לעמוד משותף אינה מוכיחה קרבה או נסיעה יחד.",
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("map", type=Path, help="private JSON map of forms, records, images and pointers")
    args = ap.parse_args()
    try:
        result = audit(json.loads(args.map.read_text("utf-8-sig"), object_pairs_hook=unique_object))
    except (KeyError, ValueError, TypeError, OSError) as exc:
        ap.error(f"invalid map: {exc}")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
