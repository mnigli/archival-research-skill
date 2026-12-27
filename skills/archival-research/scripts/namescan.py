"""Recognise a family in text you already hold. Lists lines to open, never identifications."""

import argparse
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import re
import sys
import unicodedata as ud

PEOPLE = Path(__file__).resolve().parents[1] / "references" / "people.txt"
# Consonant classes shared by three scripts. "C" covers ts and ch, which lists often swap.
LATIN = {"tsch": "C", "tch": "C", "sch": "S", "sz": "S", "sh": "S", "cz": "C", "ts": "C",
         "tz": "C", "ch": "XCS", "ck": "K", "ph": "F", "zh": "Z", "kh": "X", "th": "T",
         "č": "C", "ć": "C", "š": "S", "ś": "S", "ç": "S", "ž": "Z", "ź": "Z", "ż": "Z",
         "b": "B", "c": "CK", "d": "D", "f": "F", "g": "G", "h": "X_", "j": "_", "k": "K",
         "l": "L", "ł": "L", "m": "M", "n": "N", "p": "P", "q": "K", "r": "R", "s": "SZ",
         "ß": "S", "t": "T", "v": "VF", "w": "V", "z": "ZC"}
CYRILLIC = {"тц": "C", "дц": "C", "шч": "S", "б": "B", "в": "V", "ў": "V_", "г": "GX", "ґ": "G",
            "д": "D", "ж": "Z", "з": "Z", "к": "K", "л": "L", "м": "M", "н": "N", "п": "P",
            "р": "R", "с": "S", "т": "T", "ф": "F", "х": "X", "ц": "C", "ч": "C", "ш": "S",
            "щ": "S"}
HEBREW = {"טש": "C", "זש": "Z", "וו": "V", "ב": "BV", "ג": "G", "ד": "D", "ו": "_V", "ז": "Z",
          "ח": "X", "ט": "T", "כ": "KX", "ל": "L", "מ": "M", "נ": "N", "ס": "S", "פ": "PF",
          "צ": "C", "ק": "K", "ר": "R", "ש": "S", "ת": "TS"}
SCRIPTS = {"LATIN": LATIN, "CYRILLIC": CYRILLIC, "HEBREW": HEBREW}
FINALS = str.maketrans({"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ",
                        "װ": "וו", "ױ": "וי", "ײ": "יי"})
LITHUANIAN = re.compile(r"(?:iaus|ius|ienės?|aitės?|ytės?|iūtės?|utės?|as|is|us)$")
WORD = re.compile(r"[^\W\d_]+(?:[׳’'״\"][^\W\d_]+)*")
POINTS = re.compile("[\u0591-\u05bd\u05bf-\u05c7]")
CAP = 256


def script(word):
    names = {ud.name(c, "").split(" ")[0] for c in word if c.isalpha()}
    return names.pop() if len(names) == 1 else "OTHER"


def fold(word):
    word = re.sub(r"[׳’'\"״]", "", ud.normalize("NFC", word)).lower().translate(FINALS)
    return "".join(c for c in word if ud.category(c) != "Mn")


def bare(char):
    return ud.normalize("NFD", char)[0]


def outline(word, table):
    forms, i = {""}, 0
    while i < len(word):
        size = next((n for n in (4, 3, 2) if word[i:i+n] in table), 1)
        part = word[i:i+size]
        options = table.get(part) or table.get(bare(part), "_")
        forms = {f if o == "_" or f[-1:] == o else f + o for f in forms for o in options}
        forms = set(sorted(forms)[:CAP])
        i += size
    return forms


@lru_cache(maxsize=65536)
def skeletons(word):
    """Every plausible consonant outline of one word. Vowels and doubling are ignored."""
    word = fold(word)
    kind = script(word)
    if kind not in SCRIPTS:
        return frozenset()
    versions = {word}
    if kind == "LATIN" and len(word) > 6:
        versions.add(LITHUANIAN.sub("", word))
    return frozenset(f for v in versions for f in outline(v, SCRIPTS[kind]) if f)


def step(a, b):
    """Describe one inserted, lost or replaced consonant, otherwise None."""
    if a == b or abs(len(a) - len(b)) > 1:
        return None
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b) and a[i+1:] == b[i+1:]:
        return f"{a[i]}→{b[i]}"
    if len(a) > len(b) and a[i+1:] == b[i:]:
        return f"{a[i]}→∅"
    if len(b) > len(a) and a[i:] == b[i+1:]:
        return f"∅→{b[i]}"
    return None


@lru_cache(maxsize=256)
def target(names):
    """Several spellings of one name narrow each other. A Latin P settles an ambiguous Hebrew one."""
    sets = [skeletons(n) for n in names]
    return frozenset.intersection(*sets) or frozenset.union(*sets)


def compare(names, word):
    """Return (0, None) for a shared outline, (1, change) for one changed consonant, or None."""
    found = skeletons(word)
    # A Hebrew one-letter prefix can hide a name inside running text.
    if script(word) == "HEBREW" and len(word) > 4 and word[0] in "ולבהמשכ":
        found = found | skeletons(word[1:])
    wanted = target(tuple(names))
    if wanted & found:
        return 0, None
    changes = sorted({c for a in wanted if len(a) > 3 for b in found if (c := step(a, b))})
    return (1, changes[0]) if changes else None


def people():
    """Rows are given|forms|customary companions, or role|terms."""
    groups, roles = [], []
    for line in PEOPLE.read_text("utf-8-sig").splitlines():
        if not line or line.startswith("#"):
            continue
        kind, *fields = line.split("|")
        cells = [[w.strip() for w in f.split(",") if w.strip()] for f in fields]
        if kind == "given" and len(cells) == 2:
            groups.append(cells)
        elif kind == "role" and len(cells) == 1:
            roles += cells[0]
        else:
            raise ValueError(f"invalid people row: {line}")
    return groups, roles


def given_forms(name):
    """Separate another spelling of a name from a companion name that needs its own evidence."""
    same, companion = [name], []
    for forms, pairs in people()[0]:
        if fold(name) in map(fold, forms):
            same += forms
            companion += pairs
        elif fold(name) in map(fold, pairs):
            companion += forms
    same = list(dict.fromkeys(same))
    return {"same_name": same, "companion": [c for c in dict.fromkeys(companion) if c not in same]}


def contains(line, term):
    return re.search(rf"(?<!\w){re.escape(fold(term))}(?!\w)", fold(line)) is not None


def scan(text, names, given=(), roles=(), decoys=(), controls=(), max_near=60):
    if not names or any(not skeletons(w) for n in names for w in WORD.findall(n)):
        raise ValueError("supply surnames in Latin, Hebrew or Cyrillic letters")
    compound = [WORD.findall(n) for n in names]
    if any(len(c) > 1 for c in compound):
        raise ValueError("scan the parts of a compound surname in separate runs")
    names = [c[0] for c in compound]
    text = POINTS.sub("", ud.normalize("NFC", text))
    # Rejoin a word split between lines without changing the line numbers of the file.
    lines = re.sub(r"(?<=\w)[-¬]\n(\w+)", r"\1\n", text).split("\n")
    words = [(i, w) for i, line in enumerate(lines) for w in WORD.findall(line) if len(w) > 1]
    counts = Counter(fold(w) for _, w in words)
    # In text that uses capitals, a word starting in lower case is hardly ever a surname.
    cased = any(w[0].isupper() for _, w in words)
    skipped = {w for _, w in words if cased and w[0].islower()}
    checked = {}
    for _, word in words:
        if word not in checked and word not in skipped:
            hit = compare(names, word)
            rival = next((d for d in decoys if (c := compare([d], word)) and hit
                          and c[0] <= hit[0]), None)
            checked[word] = hit, rival

    def place(i):
        around = [lines[j].strip() for j in (i-1, i, i+1) if 0 <= j < len(lines)]
        return {"line": i + 1, "text": lines[i].strip(), "around": around}

    same, near = [], []
    for i, word in words:
        hit, rival = checked.get(word, (None, None))
        if hit:
            row = {**place(i), "form": word, "occurrences": counts[fold(word)]}
            if hit[1]:
                row["changed_consonant"] = hit[1]
            if rival:
                row["also_fits"] = rival
            (near if hit[0] else same).append(row)
    # A corruption is usually isolated. A form that repeats is probably another real family.
    near.sort(key=lambda r: ("also_fits" in r, r["occurrences"], r["line"]))
    unnamed = []
    if given:
        forms = {k: list(dict.fromkeys(f for g in given for f in given_forms(g)[k]))
                 for k in ("same_name", "companion")}
        surnames = {r["line"] for r in same}
        for i, line in enumerate(lines):
            role = next((r for r in [*roles, *people()[1]] if contains(line, r)), None)
            if not role or i + 1 in surnames:
                continue
            for kind, values in forms.items():
                form = next((v for v in values if contains(line, v)), None)
                if form:
                    unnamed.append({**place(i), "given": form, "relation": kind, "role": role})
                    break
    tests = {c: sum(compare([c], w) == (0, None) for w in {w for _, w in words}) > 0
             for c in controls}
    short = min(map(len, target(tuple(names)))) < 3
    if not tests:
        zero = "no_control_supplied"
    elif not all(tests.values()):
        zero = "control_missed_so_zero_means_nothing"
    else:
        zero = "controls_found_limits_still_apply"
    return {"status": "review_only", "lines": len(lines), "words": len(words),
            "lowercase_words_skipped": sum(w in skipped for _, w in words),
            "scripts": dict(Counter(script(w) for _, w in words)),
            "outline_too_short_to_separate_families": short,
            "controls": tests, "if_empty": zero, "same_outline": same,
            "one_consonant_away": near[:max_near], "near_not_shown": max(0, len(near)-max_near),
            "no_surname_but_role": unnamed}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("text", type=Path, help="local UTF-8 text, OCR or CSV")
    ap.add_argument("--name", action="append", required=True, help="known spelling; repeatable")
    ap.add_argument("--given", action="append", default=[], help="also find role without surname")
    ap.add_argument("--role", action="append", default=[], help="extra local title or kinship term")
    ap.add_argument("--decoy", action="append", default=[], help="a different similar surname")
    ap.add_argument("--control", action="append", default=[],
                    help="a surname you saw by eye in this text")
    ap.add_argument("--max-near", type=int, default=60)
    args = ap.parse_args()
    try:
        result = scan(args.text.read_text("utf-8-sig", errors="replace"), args.name, args.given,
                      args.role, args.decoy, args.control, args.max_near)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
