"""Fictional regressions: a misheard first letter, a mistyped unit and an ambiguous page."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / "skills" / "archival-research"
sys.path.insert(0, str(ROOT / "scripts"))
import coverage
import namescan
import registers
import scanlog
import surnames


def rows(*seeds, **options):
    return {r["query"]: r["band"] for r in surnames.generate(list(seeds), **options)["queries"]}


class FirstLetter(unittest.TestCase):
    def test_both_directions_in_three_scripts(self):
        found = rows("Pelkowicz")
        for form in ("Belkowicz", "Белкович", "בעלקוביץ"):
            self.assertEqual(found.get(form), "sound", form)
        self.assertEqual(rows("Белкович").get("Pelkowicz"), "sound")
        self.assertEqual(rows("בלקוביץ").get("Pelkowicz"), "sound")

    def test_only_where_it_applies(self):
        for seed in ("Goldstein", "Pfeffer", "Lipman", "בן־דוד"):
            self.assertNotIn("sound", rows(seed).values(), seed)

    def test_probe_is_capped_and_keeps_requested_languages(self):
        data = surnames.generate(["Pelkowicz"], ["pl", "ru"], limit=3)
        sound = [r for r in data["queries"] if r["band"] == "sound"]
        self.assertLessEqual(len(sound), 3)
        self.assertTrue({r["target"] for r in sound} <= {"raw", "pl", "ru"})
        self.assertTrue(sound)

    def test_a_documented_spelling_widens_the_scan(self):
        text = "Kagan Lejb\nBelowicz Chaim"
        first = namescan.scan(text, ["Pelkowicz"], controls=["Kagan"])
        second = namescan.scan(text, ["Pelkowicz", "Belkowicz"], controls=["Kagan"])
        self.assertEqual(first["one_consonant_away"], [])
        self.assertEqual([r["line"] for r in second["one_consonant_away"]], [2])

    def test_swap_keeps_case_but_not_for_a_look_alike(self):
        self.assertIn("Libman", rows("Lipman", langs=["pl"], swaps=[("P", "B")]))
        self.assertNotIn("LiBman", rows("Lipman", langs=["pl"], swaps=[("P", "B")]))
        self.assertIn("GoIdstein", rows("Goldstein", langs=["de"], swaps=[("l", "I")]))


class NothingDisappears(unittest.TestCase):
    def test_match_under_an_unplanned_unit_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "log.jsonl"
            scanlog.add(log, "file 12", 1, "read", "nothing", coverage.READ_FOR, "list", "no_match")
            plan = {"question": "test", "units": [{"id": "file 12", "pages": "1"}]}
            self.assertEqual(scanlog.audit_plan(log, plan)["logged_outside_plan"], [])
            scanlog.add(log, "file 12a", 5, "read", "row 3", coverage.READ_FOR, "list", "match")
            scanlog.add(log, "file 12a", 6, "read", "nothing", coverage.READ_FOR, "list", "no_match")
            self.assertEqual(scanlog.audit_plan(log, plan)["logged_outside_plan"],
                             [{"unit": "file 12a", "pages": "5-6", "findings": "5"}])

    def test_register_typing_errors(self):
        data = json.loads((ROOT / "references" / "registers.json").read_text("utf-8"))
        self.assertEqual(registers.audit(data)["same_page_except_zeros_or_case"], [])
        data["forms"]["D"]["ref"]["page"] = "09"
        pairs = registers.audit(data)["same_page_except_zeros_or_case"]
        self.assertEqual([{r["page"] for r in p} for p in pairs], [{"9", "09"}])
        data["forms"]["D"]["ref"]["page"] = "9 "
        with self.assertRaises(ValueError):
            registers.audit(data)
        data["forms"]["D"]["reff"] = data["forms"]["D"].pop("ref")
        with self.assertRaises(ValueError):
            registers.audit(data)


if __name__ == "__main__":
    unittest.main()
