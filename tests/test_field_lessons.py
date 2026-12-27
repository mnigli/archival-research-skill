"""Fictional reconstructions of research turning points, starting before the answer was known."""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import unicodedata as ud

ROOT = Path(__file__).resolve().parents[1] / "skills" / "archival-research"
sys.path.insert(0, str(ROOT / "scripts"))
import coverage
import crosscheck as cc
import namescan
import scanlog
import surnames

# An invented memorial book, printed in Belarusian. The researcher knows only the Hebrew name.
BOOK = """Памяць. Спіс ахвяр
КАГАН Абрам (1890 г.)
ЛЕРНЕР Бася (1888 г.)
ЛЯРНОВІЧ Рыва (1907 г.)
ВЯРНОВІЧ Хая (1912 г.)
ЛЕРНЕР Меер (1902 г.)
людзі пачалі працаваць
"""


def ranks(*seeds, **options):
    data = surnames.generate(list(seeds), **options)
    return data, {r["query"]: i for i, r in enumerate(data["queries"], 1)}


class PublicationLanguage(unittest.TestCase):
    def test_national_spelling_is_proposed_before_it_is_seen(self):
        data, place = ranks("לרנוביץ")
        self.assertLess(place["Lernowicz"], 10)
        self.assertLess(place["Лярновіч"], 40)
        bands = {r["query"]: r["band"] for r in data["queries"]}
        self.assertEqual(bands["Лерновский"], "alternative")
        self.assertEqual(bands["Лярновіч"], "probe")

    def test_scanner_finds_it_where_a_russian_stem_finds_nothing(self):
        self.assertNotIn("лернов", BOOK.lower())
        found = namescan.scan(BOOK, ["לרנוביץ"], decoys=["Lerner"], controls=["Каган"])
        self.assertEqual([r["form"] for r in found["same_outline"]], ["ЛЯРНОВІЧ"])
        self.assertEqual([r["form"] for r in found["one_consonant_away"]], ["ВЯРНОВІЧ"])
        self.assertEqual(found["one_consonant_away"][0]["changed_consonant"], "L→V")
        self.assertEqual(found["if_empty"], "controls_found_limits_still_apply")
        self.assertEqual(found["lowercase_words_skipped"], 4)

    def test_split_words_and_points_keep_the_file_line(self):
        text = "ראש\nЛярно-\nвіч Рыва\nלֶרְנוֹבִיץ\nВ. Lernowicz"
        found = namescan.scan(text, ["לרנוביץ"])
        self.assertEqual([r["line"] for r in found["same_outline"]], [2, 4, 5])

    def test_missing_control_invalidates_an_empty_scan(self):
        empty = namescan.scan("КАГАН Абрам", ["לרנוביץ"], controls=["Гутман"])
        self.assertEqual(empty["if_empty"], "control_missed_so_zero_means_nothing")
        self.assertFalse(empty["same_outline"])

    def test_no_generated_word_mixes_scripts(self):
        for seed in ("לרנוביץ", "שכטר", "קרמר", "ברקוביץ"):
            for row in surnames.generate([seed], limit=400)["queries"]:
                kinds = {ud.name(c).split()[0] for c in row["query"] if c.isalpha()}
                self.assertEqual(len(kinds), 1, row)

    def test_second_spelling_moves_contradictions_last(self):
        data, place = ranks("פרנוביץ", "Pernowicz")
        conflicts = [r["query"] for r in data["queries"] if "conflicts_with_another_input" in r]
        self.assertIn("Fernowicz", conflicts)
        self.assertLess(place["Pernowitz"], min(place[c] for c in conflicts))
        check = surnames.covered(data, "Kernowicz")
        self.assertIsNone(check["rank"])
        self.assertEqual(check["scan_would_flag"], "P→K")


class PersonWithoutSurname(unittest.TestCase):
    LIST = "אברהם כהן, 3 ספרים\nיונה בן השוחט, ספר אחד\nיונה הסנדלר, 2 ספרים\nבן השוחט, משה, ספר אחד"

    def test_role_and_given_name(self):
        found = namescan.scan(self.LIST, ["לרנוביץ"], given=["Jona"])
        self.assertFalse(found["same_outline"])
        self.assertEqual([r["line"] for r in found["no_surname_but_role"]], [2])

    def test_companion_name_is_not_called_a_spelling(self):
        forms = namescan.given_forms("אריה")
        self.assertIn("Leib", forms["companion"])
        self.assertNotIn("Leib", forms["same_name"])


class TwoCousins(unittest.TestCase):
    def setUp(self):
        self.case = json.loads((ROOT / "references" / "cousins.json").read_text("utf8"))

    def test_search_fields_do_not_confirm_the_candidate(self):
        ours, cousin = cc.audit(self.case)["hypotheses"]
        self.assertEqual(ours["used_only_to_find"], ["I1"])
        self.assertFalse(ours["evidence"]["supports"])
        self.assertEqual([r["record"] for r in cousin["evidence"]["supports"]], ["U1"])
        self.case["hypotheses"][0]["evidence"][0]["fields"].append("parents")
        self.assertFalse(cc.audit(self.case)["hypotheses"][0]["used_only_to_find"])

    def test_silence_needs_the_witness_baseline(self):
        ours = cc.audit(self.case)["hypotheses"][0]
        self.assertEqual(ours["blocked_absences"], {"W1": ["asked", "baseline"]})
        self.case["records"]["W1"]["checks"] = dict.fromkeys(cc.SILENCE, True)
        ours = cc.audit(self.case)["hypotheses"][0]
        self.assertIn("W1", [r["record"] for r in ours["evidence"]["challenges"]])


class HonestCoverage(unittest.TestCase):
    def setUp(self):
        text = (ROOT / "references" / "stuck.md").read_text("utf8")
        self.log = json.loads(re.search(r"```json\n(.*?)```", text, re.S)[1])

    def test_documented_example_blocks_early_conclusions(self):
        result = coverage.audit(self.log)
        unit = result["units"][0]
        self.assertFalse(unit["may_say_absent"])
        self.assertFalse(unit["may_say_page_missing"])
        self.assertEqual(unit["identify_first"], "31-40")
        self.assertIn("19-40", unit["wording"])
        self.assertEqual([q["state"] for q in result["queries"]],
                         ["unverified_zero", "zero_for_this_query"])

    def test_full_reading_and_failed_tool(self):
        self.log["units"][0].update(seen="1-40", legible="1-40", identified="1-40",
                                    read_for=list(coverage.READ_FOR), machine_found=10, outcome="no_match")
        self.log["queries"][0]["control"] = {"typed": "ידוע", "found": False}
        result = coverage.audit(self.log)
        self.assertTrue(result["units"][0]["may_say_absent"])
        self.assertEqual(result["queries"][0]["state"], "tool_failed")

    def test_invalid_log_is_rejected(self):
        for change in ({"seen": "39-41"}, {"legible": "19"}, {"pages": "x"}, {"machine_found": 11}):
            unit = {**self.log["units"][0], **change}
            with self.assertRaises(ValueError):
                coverage.audit({**self.log, "units": [unit]})


class PageLog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = Path(folder.name) / "scan.jsonl"

    def add(self, page, status="read", read_for=("surname",)):
        scanlog.add(self.log, "תיק 12", page, status, "הערה", read_for)

    def test_stops_an_early_claim_and_resumes(self):
        for page in (1, 2, 4):
            self.add(page)
        self.add(5, "blocked", ())
        state = scanlog.summary(self.log, "תיק 12", "1-6")
        self.assertEqual((state["next"], state["never_opened"]), (3, "3,6"))
        self.assertEqual([r["page"] for r in state["open_again"]], [5])
        self.assertFalse(state["result"]["may_say_absent"])

    def test_repeated_image_leaves_its_page_missing(self):
        for page in (1, 2, 4):
            self.add(page, read_for=scanlog.coverage.READ_FOR)
        self.add(3, "duplicate", ())
        state = scanlog.summary(self.log, "תיק 12", "1-4")
        self.assertEqual((state["next"], state["result"]["seen"]), (3, "3/4"))
        self.assertFalse(state["result"]["may_say_absent"])

    def test_warns_when_the_log_was_filled_at_the_end(self):
        for page in range(1, 11):
            self.add(page)
        self.assertIsNone(scanlog.summary(self.log, "תיק 12", "1-11")["warning"])
        self.add(11)
        self.assertIn("11 pages", scanlog.summary(self.log, "תיק 12", "1-11")["warning"])

    def test_steady_reading_is_not_a_burst(self):
        rows = [{"time": f"2030-01-01T10:{minute:02}:00+00:00"} for minute in range(30)]
        self.assertEqual(scanlog.longest_burst(rows), 1)

    def test_every_page_must_be_read_for_the_same_purpose(self):
        self.add(1, read_for=scanlog.coverage.READ_FOR)
        self.add(2)
        state = scanlog.summary(self.log, "תיק 12", "1-2")
        self.assertEqual(state["coverage_entry"]["read_for"], ["surname"])
        self.assertFalse(state["result"]["may_say_absent"])
        self.add(2, read_for=scanlog.coverage.READ_FOR)
        state = scanlog.summary(self.log, "תיק 12", "1-2")
        self.assertTrue(state["result"]["coverage_complete"])
        self.assertFalse(state["result"]["may_say_absent"])
        self.assertIsNone(state["next"])

    def test_damaged_log_is_not_rewritten(self):
        self.add(1)
        broken = self.log.read_bytes() + b'{"page": 2'
        self.log.write_bytes(broken)
        with self.assertRaises(ValueError):
            self.add(3)
        self.assertEqual(self.log.read_bytes(), broken)


class PlaceNames(unittest.TestCase):
    def test_invented_place_across_scripts(self):
        found = namescan.scan("Sosnożec Nowy\nСосножец\nZielonka", ["סוסנוז׳ץ"])
        self.assertEqual([r["line"] for r in found["same_outline"]], [1, 2])


class CommandLine(unittest.TestCase):
    def test_new_commands(self):
        def run(name, *args):
            cmd = [sys.executable, "-B", str(ROOT / "scripts" / name), *args]
            return json.loads(subprocess.check_output(cmd))

        data = run("surnames.py", "לרנוביץ", "--check", "Лярновіч")
        self.assertTrue(data["checked"][0]["rank"])
        self.assertNotIn("queries", data)
        people = str(ROOT / "references" / "people.txt")
        self.assertTrue(run("namescan.py", people, "--name", "Kagan", "--given", "יונה"))
        self.assertTrue(all(len(k) == 2 for k in namescan.people()[0]))


if __name__ == "__main__":
    unittest.main()
