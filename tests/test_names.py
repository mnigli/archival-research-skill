import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "skills" / "archival-research"
sys.path.insert(0, str(ROOT / "scripts"))
import surnames


def names(seed, **kw):
    data = surnames.generate([seed], **kw)
    return {r["query"] for r in data["queries"]}


class Surnames(unittest.TestCase):
    def test_multilingual_family(self):
        results = names("ברקוביץ׳")
        self.assertGreater(len(results), 30)
        self.assertTrue({"Berkowicz", "Berkowitz", "Berkovitch", "Berkovich", "Berkovičius",
                         "Berkovicius", "Беркович", "ברקוביץ"} <= results)

    def test_reverse_and_unwritten_vowels(self):
        self.assertTrue({"Goldstein", "גולדשטיין"} <= names("Гольдштейн"))
        self.assertIn("Weinberg", names("וינברג"))
        self.assertIn("Schlesinger", names("שלזינגר"))
        self.assertIn("Jakubowicz", names("יעקובוביץ"))
        self.assertIn("Katz", names("כ״ץ"))

    def test_compounds(self):
        result = names("בן־דוד")
        self.assertTrue({"בן דוד", "בן-דוד", "Ben David", "Ben-David", "BenDavid"} <= result)
        self.assertIn("Šternbergas", names("שטרנברג"))
        self.assertNotIn("Šternasbergas", names("שטרנברג"))

    def test_north_africa(self):
        self.assertTrue({"Azoulay", "Azulay", "Azoulaï", "Azoulai"} <= names("אזולאי"))
        self.assertTrue({"Bitton", "Biton"} <= names("ביטון"))
        self.assertIn("Aboulafia", names("אבולעפיה"))

    def test_inflected_forms_and_marks(self):
        self.assertTrue({"Rabinowska", "Рабиновская"} <= names("Rabinowski"))
        self.assertTrue({"Weiß", "Weiss"} <= names("וייס"))
        self.assertIn("Гольдштейн", names("Goldstein"))
        self.assertNotIn("Гольдштеин", names("Goldstein"))

    def test_targets_limit_and_inputs_first(self):
        data = surnames.generate(["גולדשטיין", "Goldstein"], ["pl", "ru"], limit=3)
        self.assertEqual(data["status"], "search_probes_only")
        self.assertEqual([r["band"] for r in data["queries"][:2]], ["input", "input"])
        self.assertLessEqual(data["count"], 8)
        self.assertTrue(data["capped_inputs"])
        self.assertTrue(all(r["target"] in {"raw", "pl", "ru"} for r in data["queries"]))
        self.assertEqual(len({r["query"].lower() for r in data["queries"]}), data["count"])

    def test_explicit_ocr_edits_never_chained(self):
        opts = dict(langs=["de"], swaps=[("l", "1"), ("s", "5")])
        data = surnames.generate(["Goldstein"], **opts)
        probes = {r["query"] for r in data["queries"] if r["band"] == "ocr"}
        self.assertIn("Go1dstein", probes)
        self.assertIn("Gold5tein", probes)
        self.assertNotIn("Go1d5tein", probes)
        self.assertNotIn("Go1dstein", names("Goldstein"))

    def test_unsupported_or_mixed_script_remains_a_seed(self):
        for seed in ("الحداد", "Golדstein", "Голдש"):
            data = surnames.generate([seed])
            self.assertTrue(data["warnings"])
            self.assertTrue(all(r["band"] in {"input", "format"} for r in data["queries"]))

    def test_reject_invalid_parameters(self):
        for options in ({"limit": 0}, {"langs": ["zz"]}, {"swaps": [("", "x")]}):
            with self.assertRaises(ValueError):
                names("Rosen", **options)
