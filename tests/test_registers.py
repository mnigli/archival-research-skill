"""Fictional page references, duplicate forms and the boundary between reading and finding."""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / "skills" / "archival-research"
sys.path.insert(0, str(ROOT / "scripts"))
import coverage
import registers
import scanlog


def cli(script, *args):
    return subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / script), *args],
                          cwd=Path(__file__).parent, capture_output=True, encoding="utf-8")


class FormMap(unittest.TestCase):
    def setUp(self):
        self.example = ROOT / "references" / "registers.json"
        self.data = json.loads(self.example.read_text("utf-8"))

    def test_counts_can_coincide_despite_many_to_many_links(self):
        result = json.loads(cli("registers.py", self.example).stdout)
        self.assertEqual(result["counts"], {"records": 4, "images": 4, "forms": 4})
        self.assertEqual(result["records_with_several_forms"], {"catalog/51": ["A", "B"]})
        self.assertEqual(result["forms_under_several_records"], {"A": ["catalog/51", "index/84"]})
        self.assertEqual(result["images_with_several_forms"], {"film-X/031/back": ["A", "B"]})
        self.assertEqual(list(result["forms_on_several_images"]), ["A"])

    def test_shared_reference_requires_same_scope_list_and_page(self):
        result = registers.audit(self.data)
        north, south = result["pages_to_request_or_read"]
        self.assertEqual(north["entries_by_form"], {"A": "203", "D": "204"})
        self.assertEqual(south["entries_by_form"], {"C": "204"})
        self.assertEqual(result["without_verified_reference"], ["B"])
        for field in ("series", "page", "list"):
            ref = self.data["forms"]["D"]["ref"]
            original = ref[field]
            ref[field] = "0" + original
            self.assertEqual(len(registers.audit(self.data)["pages_to_request_or_read"]), 3)
            ref[field] = original

    def test_ambiguous_entry_keeps_both_forms(self):
        self.data["forms"]["D"]["ref"]["entry"] = "203"
        page = registers.audit(self.data)["pages_to_request_or_read"][0]
        self.assertEqual(page["repeated_entry"], {"203": ["A", "D"]})
        self.assertEqual(len(page["entries_by_form"]), 2)

    def test_unscoped_reference_is_rejected(self):
        del self.data["forms"]["A"]["ref"]["series"]
        with self.assertRaises(ValueError):
            registers.audit(self.data)


class ReadingLog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = Path(folder.name) / "test.jsonl"

    def record(self, page, outcome, status="read", fields=coverage.READ_FOR):
        scanlog.add(self.log, "X", page, status, "test", fields, "label", outcome)

    def test_large_sparse_identifiers_and_bounded_expansion(self):
        self.assertEqual(coverage.pages("801222-801223,2000005", "X"), {801222, 801223, 2000005})
        for invalid in ("0", "9-6", "1-999999999999", "1-60000,90001-140000"):
            with self.assertRaises(ValueError):
                coverage.pages(invalid, "X")

    def test_legacy_log_never_infers_a_negative_or_rewrites_the_file(self):
        self.record(600002, "match")
        row = json.loads(self.log.read_text("utf-8"))
        del row["outcome"]
        self.log.write_text(json.dumps(row) + "\n", encoding="utf-8")
        original = self.log.read_bytes()
        result = scanlog.summary(self.log, "X", "600002")["result"]
        self.assertTrue(result["coverage_complete"])
        self.assertEqual(result["outcome"], "unassessed")
        self.assertFalse(result["may_say_absent"])
        self.assertNotIn("לא נמצא", result["wording"])
        self.assertEqual(original, self.log.read_bytes())

    def test_unseen_and_reclassified_images_cannot_close_a_gap(self):
        self.record(1, "no_match")
        self.record(1, "unassessed", "duplicate", ())
        self.record(2, "unassessed", "blocked", ())
        state = scanlog.summary(self.log, "X", "1-2")
        self.assertEqual(state["coverage_entry"]["identified"], "")
        self.assertEqual(state["result"]["identify_first"], "1-2")
        self.assertFalse(state["result"]["may_say_page_missing"])
        self.assertFalse(state["result"]["may_say_absent"])

    def test_outcomes_and_missing_purposes_are_page_specific(self):
        self.record(1, "match")
        self.record(2, "candidate")
        self.record(3, "no_match", fields=("surname",))
        state = scanlog.summary(self.log, "X", "1-3")
        self.assertEqual(state["pages_by_outcome"]["candidate"], "2")
        self.assertEqual(state["pages_by_outcome"]["match"], "1")
        self.assertEqual(state["missed_on_read_pages"], {"role": "3", "given": "3"})
        self.assertFalse(state["result"]["may_say_absent"])
        self.assertNotIn("לא נמצא", state["result"]["wording"])

    def test_no_match_needs_every_page_and_a_successful_machine_check_if_used(self):
        self.record(1, "no_match")
        unit = {"id": "X", "pages": "1-2", "machine_checked": 8, "machine_found": 8}
        plan = {"question": "test", "units": [unit]}
        def allowed():
            return scanlog.audit_plan(self.log, plan)["units"][0]["may_say_absent"]
        self.assertFalse(allowed())
        self.record(2, "candidate")
        self.assertFalse(allowed())
        self.record(2, "no_match")
        self.assertTrue(allowed())
        unit["machine_found"] = 7
        self.assertFalse(allowed())
        unit["legible"] = "1-2"
        with self.assertRaises(ValueError):
            allowed()

    def test_documented_plan_from_outside_skill(self):
        contents = (ROOT / "references" / "stuck.md").read_text("utf-8")
        plan = json.loads(re.findall(r"```json\n(.*?)```", contents, re.S)[1])
        path = self.log.with_suffix(".json")
        path.write_text(json.dumps(plan), encoding="utf-8-sig")
        cmd = cli("scanlog.py", self.log, "--unit", "תיק 12", "--page", "301204", "--status", "read",
                  "--read-for", "surname,given,role", "--note", "תרגיל", "--outcome", "candidate")
        self.assertEqual(cmd.returncode, 0, cmd.stderr)
        report = json.loads(cli("scanlog.py", self.log, "--plan", path).stdout)
        self.assertEqual(report["units"][0]["outcome"], "candidate")
        self.assertEqual(report["progress"][0]["never_opened"], "301205,302010")

    def test_invalid_observations_never_append(self):
        for state, outcome in (("blocked", "match"), ("skimmed", "no_match"), ("read", "bogus")):
            with self.assertRaises(ValueError):
                self.record(1, outcome, state)
        cmd = cli("scanlog.py", self.log, "--unit", "X", "--page", "9", "--pages", "1-2",
                  "--status", "read", "--read-for", "surname", "--note", "test")
        self.assertNotEqual(cmd.returncode, 0)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
