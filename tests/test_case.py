import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / "skills" / "archival-research"
sys.path.insert(0, str(ROOT / "scripts"))
import crosscheck as cc


class Archive(unittest.TestCase):
    def setUp(self):
        path = ROOT / "references" / "example.json"
        self.case = json.loads(path.read_text("utf8"), object_pairs_hook=cc.unique_object)
        self.records = self.case["records"]
        self.sources = self.case["sources"]

    def test_two_step_lead_and_bracket(self):
        r = cc.audit(self.case)
        paths = [p["records"] for p in r["context"]["review_only"]]
        self.assertIn(["A1", "C1", "B1"], paths)
        self.assertNotIn(["A1", "I1", "C1"], paths)
        gap = r["alignments"][0]["inspect_intervals"][0]
        self.assertEqual((gap["left"], gap["right"]), (["A1"], ["B1"]))
        self.assertEqual(r["citations"]["J1"]["origins"], ["A"])

    def test_leave_one_origin_out(self):
        h = cc.audit(self.case)["hypotheses"][0]
        self.assertEqual(h["remaining_records_after_removing_origin"]["A"],
                         {"supports": ["C1"], "challenges": ["B1"]})
        self.sources["C"]["parents"] = None
        h = cc.audit(self.case)["hypotheses"][0]
        self.assertIn("C", h["unresolved_origins"])
        self.assertEqual(h["remaining_records_after_removing_origin"]["A"]["supports"], [])

    def test_unknown_coverage_is_not_a_disproof(self):
        h = cc.audit(self.case)["hypotheses"][0]
        self.assertIn("variants", h["blocked_absences"]["N1"])
        self.assertNotIn("N1", [r["record"] for r in h["evidence"]["challenges"]])
        self.records["N1"]["checks"] = dict.fromkeys(cc.COVERAGE, True)
        self.assertFalse(cc.audit(self.case)["hypotheses"][0]["blocked_absences"])
        self.records["N1"]["keys"] = {"guardian": "winter/G8"}
        with self.assertRaises(ValueError):
            cc.audit(self.case)

    def test_repeated_anchor_and_inversion(self):
        self.case["series"][0]["right"].reverse()
        self.assertEqual(cc.audit(self.case)["alignments"][0]["status"], "order_conflict")
        self.records["B1"]["keys"]["file"] = "winter/31"
        a = cc.audit(self.case)["alignments"][0]
        self.assertEqual(a["ambiguous"], ["winter/31"])
        self.assertEqual(a["status"], "insufficient_unique_anchors")
        self.assertFalse(a["inspect_intervals"])

    def test_scope_and_type_of_key(self):
        data = cc.audit(self.case, limit=2)["context"]
        self.assertFalse(data["review_only"])
        self.assertEqual(data["skipped_common_keys"][0]["field"], "guardian")
        self.records["A1"]["keys"] = {"file": "winter/G8"}
        self.assertFalse(cc.audit(self.case)["context"]["review_only"])

    def test_partial_dates(self):
        self.case["before"] += [["B1", "C1"], ["A1", "A0"]]
        self.records["A1"]["when"] = ["1909-11", "1910"]
        states = [p["result"] for p in cc.audit(self.case)["chronology"]]
        self.assertEqual(states, ["overlap_or_same_day", "ordered", "reversed", "missing_date"])
        self.assertEqual(cc.period("1904-02")[1].day, 29)
        for bad in (["1915", "1909"], "1900-02-29", "1910-13"):
            with self.assertRaises(ValueError):
                cc.period(bad)

    def test_invalid_provenance(self):
        self.sources["A"]["parents"] = ["J"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            cc.audit(self.case)
        self.sources["A"]["parents"] = ["missing"]
        with self.assertRaisesRegex(ValueError, "unknown source"):
            cc.audit(self.case)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            json.loads('{"a":1,"a":2}', object_pairs_hook=cc.unique_object)
