"""Generate local search probes. No query is sent and no name is verified here."""

import argparse
from collections import defaultdict
from functools import lru_cache
import itertools
import json
from pathlib import Path
import re
import sys
import unicodedata as ud

import namescan

TABLE = Path(__file__).resolve().parents[1] / "references" / "spellings.txt"
FINAL = str.maketrans("כמנפצ", "ךםןףץ")
MEDIAL = str.maketrans("ךםןףץ", "כמנפצ")
FOLD = str.maketrans({"ł": "l", "Ł": "L", "ß": "ss", "æ": "ae", "ø": "o",
                      "װ": "וו", "ױ": "וי", "ײ": "יי"})
BOUNDARY = re.compile(r"[-\s‐‑–—־]+")
QUOTES = re.compile(r"""['’‘"״׳“”]""")
BANDS = ("input", "format", "probe", "mixed", "sound", "alternative", "wide", "ocr")
SPELLINGS = ("format", "probe", "mixed", "wide")
WIDTH = 80
# Clerks who wrote by ear confused these two at the start of a name, in either direction.
VOICED = {"p": "b", "b": "p", "п": "б", "б": "п", "פ": "ב", "ב": "פ"}
# These are derived from the Russian column. National books often use the national spelling.
DERIVED = ("be", "uk")
MIXABLE = ("pl", "de", "en", "fr", "es")
# Branches of one family may keep different endings. This is another name, not another spelling.
ENDINGS = {
    "HEBREW": (re.compile("(אוויטש|אוויצ|וביצ|וביטש|ובסקי|אווסקי|וב|אוו)$"),
               ("וביצ", "ובסקי", "וב", "")),
    "LATIN": (re.compile("(owicz|owitz|ovitz|ovich|ovitch|owitsch|owski|ovsky|ovski|ow|ov)$"),
              ("owicz", "owski", "ow", "")),
    "CYRILLIC": (re.compile("(ович|овіч|овский|оўскі|овський|ов|оў)$"),
                 ("ович", "овский", "ов", "")),
}


# Hebrew leaves many vowels out. The most common choices come first.
VOWELS = {"ru": "еаио", "uk": "еаио", "be": "еяаіо", "yi": "עאי"}


def needs_vowel(before, after, first, last):
    """Could these two Hebrew consonants be spoken together at the edge of a word?"""
    if first:
        return not (after in "רל" and before in "בגדטכקפתשסז" or before in "שסצז"
                    or before + after in ("קנ", "גנ"))
    return last and after in "רלנמ" and not (before == "ר" or before == "ל" and after == "מ")


def plain(s):
    # Keep Cyrillic short i distinct from i even in a diacritic-insensitive probe.
    text = ud.normalize("NFC", s.translate(FOLD))
    return "".join(ch if ch in "йЙ" else "".join(c for c in ud.normalize("NFD", ch)
                                                  if ud.category(c) != "Mn") for ch in text)


def clean(s):
    s = re.sub(r"[׳’']", "׳", ud.normalize("NFC", s))
    return re.sub(r"(?<![צזג])׳|[\"״“”‘]", "", s).lower().translate(MEDIAL)


def script(s):
    letters = [ud.name(c, "").split(" ")[0] for c in s if c.isalpha()]
    return letters[0] if letters and len(set(letters)) == 1 else "OTHER"


def derive(lang, options):
    """Common Belarusian or Ukrainian renderings of a Russian fragment, as search hints."""
    result = []
    for s in options:
        if lang == "be":
            s = s.replace("щ", "шч").replace("ский", "скі").replace("цкий", "цкі")
            s = re.sub("(?<=[оеаэ])в(?=с|$)", "ў", s.replace("и", "і"))
            forms = [s, s.replace("е", "я", 1), s.replace("о", "а", 1), s.replace("е", "э", 1)]
        else:
            s = s.replace("ский", "ський").replace("цкий", "цький").replace("э", "е")
            forms = [s.replace("ы", "и"), s.replace("и", "і") if "ий" not in s else s]
        result += forms
    return list(dict.fromkeys(result))


def rules():
    lines = [s for s in TABLE.read_text("utf-8-sig").splitlines() if s and not s.startswith("#")]
    langs = lines[0].split("|")[1:]
    index = defaultdict(list)
    for number, line in enumerate(lines[1:], 1):
        scope, *fields = line.split("|")
        if len(fields) != len(langs) or scope not in {"head", "tail", "inner", "part", "word"}:
            raise ValueError(f"invalid spelling row {number}")
        target = {lang: col.split(",") for lang, col in zip(langs, fields)}
        target |= {lang: derive(lang, target["ru"]) for lang in DERIVED}
        lookup = defaultdict(set)
        for lang, options in target.items():
            for word in options:
                token = clean(word)
                if not token:
                    raise ValueError(f"empty fragment at row {number}")
                lookup[token].add(lang)
        for token, used in lookup.items():
            index[token[0]].append((token, scope, used, target))
    return [*langs, *DERIVED], index


LANGS, INDEX = rules()


def tokens(word, source=None):
    word = clean(word)
    if script(word) == "HEBREW":
        word = plain(word).removesuffix("׳") if word.endswith("יצ׳") else plain(word)
    i = 0
    while i < len(word):
        matches = []
        for token, scope, langs, target in INDEX.get(word[i], []):
            if not word.startswith(token, i):
                continue
            ends = i + len(token) == len(word)
            if scope == "word" and (i or not ends):
                continue
            if scope == "tail" and not ends or scope == "head" and i:
                continue
            if scope == "inner" and (not i or ends):
                continue
            matches.append((token, source in langs, target))
        if not matches:
            if word[i] in "ьъ":
                i += 1
                continue
            # A partial conversion would produce mixed scripts and misleading probes.
            return
        longest = max(len(row[0]) for row in matches)
        matches = [r for r in matches if len(r[0]) == longest]
        matches.sort(key=lambda x: not x[1])
        yield word[i:i+longest], [r[2] for r in matches]
        i += longest
    yield "", []


def best(items):
    """Cap partial words. Cost controls enumeration order only."""
    by_form = {}
    for cost, form, trace in items:
        if form not in by_form or by_form[form][0] > cost:
            by_form[form] = cost, form, trace
    return sorted(by_form.values(), key=lambda r: r[0])[:WIDTH]


def combine(prefixes, ends):
    return best((a + b, pre + post, t + u)
                for a, pre, t in prefixes for b, post, u in ends)


@lru_cache(maxsize=2048)
def render(word, lang, source):
    if script(word) not in {"LATIN", "HEBREW", "CYRILLIC"}:
        return []
    parts = list(tokens(word, source))
    if len(parts) < 2 or parts[-1][0] != "":
        return []
    parts.pop()
    hebrew = script(word) == "HEBREW"
    outputs = [(0, "", [])]
    for i, (raw, alternatives) in enumerate(parts):
        choices = []
        for j, row in enumerate(alternatives):
            for k, fragment in enumerate(row[lang]):
                # Avoid Lithuanian nominative endings inside a compound.
                if lang == "lt" and i < len(parts) - 1 and fragment.endswith(("as", "is", "us")):
                    if fragment[:-2] in row[lang]:
                        continue
                    fragment = fragment[:-2]
                if not i and fragment == "ck":
                    continue
                # Belarusian e → ya is a first-syllable probe only.
                if lang == "be" and i and "я" in fragment and "я" not in "".join(row["ru"]):
                    continue
                cost = j + min(k, 2)
                if fragment.endswith(("ska", "ская", "цкая", "ова")):
                    cost += 2  # A different inflection needs independent review.
                choices.append((cost, fragment, [f"{raw}→{fragment}"]))
            # Clerks joined a Polish stem to a German ending, or the reverse.
            suffix = any(s.endswith(("ич", "ский", "цкий")) for s in row["ru"])
            if lang in MIXABLE and suffix and i and i == len(parts) - 1 and not j:
                own = set(row[lang])
                for other in MIXABLE:
                    choices += [(3, f, [f"{raw}→{f}", f"mixed {lang}+{other}"])
                                for f in row[other][:4] if f not in own]
        # One possible unwritten vowel between Hebrew consonants. Never repair the input.
        prev = parts[i-1][0] if i else ""
        if hebrew and i and lang != "he" and prev[-1] not in "אהויע" and raw[0] not in "אהויע":
            first, last = i == 1 and len(prev) == 1, i == len(parts) - 1 and len(raw) == 1
            needed = needs_vowel(prev[-1], raw[0], first, last)
            if needed or len(prev) == len(raw) == 1:
                vowels = VOWELS.get(lang, "eaio")
                extra = [(c + (n > 1 if needed else 2), v+f, [f"∅→{v}", *t])
                         for c, f, t in choices for n, v in enumerate(vowels)
                         if v != "я" or first]
                choices = [(c + 2*needed, f, t) for c, f, t in choices] + extra
        outputs = combine(outputs, best(choices))
    result = []
    for cost, value, trace in outputs:
        if lang in ("he", "yi"):
            if value.endswith("׳"):
                value = value.translate(MEDIAL)
            else:
                value = value[:-1].translate(MEDIAL) + value[-1:].translate(FINAL)
        else:
            value = value[:1].upper() + value[1:]
        result.append((cost, value, trace))
    return best(result)


def candidates(seed, langs, source):
    full = ud.normalize("NFC", seed)
    simple = QUOTES.sub("", plain(full))
    clean_boundary = BOUNDARY.sub(" ", simple).strip()
    formats = [plain(full), QUOTES.sub("", full), simple, clean_boundary]
    for base in (full, clean_boundary):
        if BOUNDARY.search(base):
            formats.extend(BOUNDARY.sub(sep, base) for sep in (" ", "-", ""))
    for form in dict.fromkeys(formats):
        if form:
            yield "format", "raw", form, ["spacing/marks"]
    unsupported = True
    for lang in langs:
        phrases = [(0, "", [])]
        for i, word in enumerate(BOUNDARY.split(full)):
            pieces = render(word, lang, source) or render(plain(word), lang, source)
            if not pieces:
                phrases = []
                break
            if i:
                phrases = combine(phrases, [(0, " ", []), (1, "-", ["hyphen"]),
                                              (1, "", ["joined"])])
            phrases = combine(phrases, pieces)
        for cost, form, trace in phrases:
            unsupported = False
            mixed = cost == 3 and any(t.startswith("mixed ") for t in trace)
            yield "mixed" if mixed else "wide" if cost >= 2 else "probe", lang, form, trace
            if plain(form) != form:
                yield "wide", lang, plain(form), trace + ["plain"]
    if unsupported:
        yield "warning", "raw", seed, ["supply another spelling in a supported script"]


def alternatives(seed, langs, source):
    """Other surnames a branch may have used. Each needs evidence that the change happened."""
    word = clean(seed)
    kind = script(word)
    if kind not in ENDINGS or BOUNDARY.search(word):
        return
    pattern, endings = ENDINGS[kind]
    match = pattern.search(word)
    if not match or match.start() < 2:
        return
    stem, used = word[:match.start()], namescan.skeletons(match.group())
    for ending in endings:
        if namescan.skeletons(ending) & used:
            continue
        for lang in langs:
            for cost, form, _ in render(stem + ending, lang, source)[:2]:
                yield "alternative", lang, form, [f"-{match.group()} → -{ending or '∅'}",
                                                  "different surname, needs evidence"]


def first_letter(form):
    """The same name heard with P for B, or B for P. An index files it under another letter."""
    start = plain(form).lower()
    other = VOICED.get(start[:1])
    if not other:
        return None
    # Skip clusters such as Plk that come from vowels Hebrew left out.
    if script(form) != "HEBREW" and not re.search("[aeiouyаеиоуыэюяіє]", start[:3]):
        return None
    return (other.upper() if form[0].isupper() else other) + form[1:]


def literal_edits(value, swaps):
    for old, new in swaps:
        for m in re.finditer(re.escape(old), value, re.I):
            # P=B also means p=b. A mixed pair such as l=I is a look-alike and stays literal.
            put = new
            if old.isupper() and new.isupper() and m.group().islower():
                put = new.lower()
            elif old.islower() and new.islower() and m.group().isupper():
                put = new.upper()
            form = value[:m.start()] + put + value[m.end():]
            if form and script(form) == script(value):
                yield form, f"{m.group()}→{put or '∅'}"


def generate(seeds, langs=None, source=None, limit=160, swaps=()):
    """Keep user inputs first, then rotate between target languages within a band."""
    langs = tuple(dict.fromkeys(LANGS if langs is None else langs))
    if not langs or set(langs) - set(LANGS) or (source and source not in LANGS):
        raise ValueError("unknown language")
    seeds = list(dict.fromkeys(s.strip() for s in seeds))
    if not seeds or any(not any(c.isalpha() for c in s) or len(s) > 128 for s in seeds):
        raise ValueError("supply surnames of 1–128 characters containing letters")
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000 per input")
    if len(swaps) > 20 or any(not a or len(a) > 10 or len(b) > 10 for a, b in swaps):
        raise ValueError("use at most 20 explicit short OCR substitutions")
    rows, seen, notes = [], set(), []
    # Several supplied spellings limit an ambiguous letter, such as Hebrew pe at the start.
    outlines = [namescan.skeletons(s) for s in seeds if not BOUNDARY.search(s)]
    shared = frozenset.intersection(*outlines) if len(outlines) == len(seeds) > 1 else frozenset()

    def contradicts(form):
        return bool(shared) and not namescan.skeletons(form) & shared
    truncated = []

    def add(seed, band, lang, form, trace):
        if form.lower() in seen:
            return False
        seen.add(form.lower())
        row = {"query": form, "band": band, "target": lang, "seed": seed, "steps": trace}
        if band in SPELLINGS[1:] and contradicts(form):
            row["conflicts_with_another_input"] = True
        rows.append(row)
        return True

    for seed in seeds:
        add(seed, "input", "raw", seed, [])
    for seed in seeds:
        pools = {band: defaultdict(list) for band in SPELLINGS}
        pools["conflicts"] = defaultdict(list)
        for band, lang, form, trace in candidates(seed, langs, source):
            if band == "warning":
                notes.append([seed, *trace])
            else:
                pool = "conflicts" if band != "format" and contradicts(form) else band
                pools[pool][lang].append((band, lang, form, trace))
        made = 0
        for by_language in pools.values():
            for batch in itertools.zip_longest(*by_language.values()):
                for entry in filter(None, batch):
                    if made < limit:
                        made += add(seed, *entry)
                    elif entry[2].lower() not in seen:
                        truncated.append(seed)
                        break
                if seed in truncated:
                    break
            if seed in truncated:
                break
    # Small separate caps keep a misheard first letter and possible name changes apart.
    for seed in seeds:
        made = 0
        # In a compound the first part is often a separate word, such as Ben.
        if BOUNDARY.search(seed) or clean(seed).startswith(("pf", "ph")):
            continue
        for r in [v for v in rows if v["seed"] == seed and v["band"] in ("input", *SPELLINGS)]:
            form = first_letter(r["query"])
            if form and made < min(limit, 80):
                made += add(seed, "sound", r["target"], form, [r["query"], "first letter by ear"])
    for seed in seeds:
        made = 0
        for entry in alternatives(seed, langs, source):
            if made < min(limit, 40):
                made += add(seed, *entry)
    # Deliberately no chains of OCR substitutions. These queries have a separate cap.
    for seed in seeds:
        count = 0
        for r in [v for v in rows if v["seed"] == seed and v["band"] != "ocr"]:
            for form, action in literal_edits(r["query"], swaps):
                if count >= limit:
                    if seed not in truncated:
                        truncated.append(seed)
                    break
                count += add(seed, "ocr", r["target"], form, [r["query"], action])
            if count >= limit:
                break
    rows.sort(key=lambda r: ("conflicts_with_another_input" in r, BANDS.index(r["band"])))
    return {"status": "search_probes_only", "warnings": notes, "capped_inputs": truncated,
            "count": len(rows), "queries": rows}


def covered(data, spelling):
    """Would this list have reached a spelling that was found later?"""
    for rank, row in enumerate(data["queries"], 1):
        if row["query"].casefold() == spelling.casefold():
            return {"spelling": spelling, "rank": rank, "band": row["band"]}
    seeds = [r["query"] for r in data["queries"] if r["band"] == "input"]
    change = namescan.compare(seeds, spelling)
    return {"spelling": spelling, "rank": None,
            "scan_would_flag": "no" if change is None else change[1] or "same_outline"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("names", nargs="+", help="one person/family, one spelling per argument")
    ap.add_argument("--languages", default=",".join(LANGS), help="comma-separated targets")
    ap.add_argument("--source", choices=LANGS, help="prefer this table column on ties")
    ap.add_argument("--limit", type=int, default=160, help="cap expansions per seed and OCR pass")
    ap.add_argument("--swap", action="append", default=[], metavar="FROM=TO",
                    help="one literal reading error per query, based on the page")
    ap.add_argument("--check", action="append", default=[], metavar="SPELLING",
                    help="was a spelling found later already on this list?")
    ap.add_argument("--list", action="store_true", help="one query per line, for local tools")
    args = ap.parse_args()
    if any("=" not in s for s in args.swap):
        ap.error("expected --swap FROM=TO")
    try:
        data = generate(args.names, args.languages.split(","), args.source, args.limit,
                        [s.split("=", 1) for s in args.swap])
    except ValueError as exc:
        ap.error(str(exc))
    if args.check:
        data["checked"] = [covered(data, s) for s in args.check]
        if not args.list:
            data.pop("queries")
    sys.stdout.reconfigure(encoding="utf-8")
    if args.list:
        for row in data["queries"]:
            print(row["query"])
        if data["warnings"] or data["capped_inputs"]:
            print("Check coverage and limits in the JSON output.", file=sys.stderr)
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
