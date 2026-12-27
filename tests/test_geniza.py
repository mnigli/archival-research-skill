import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1] / "skills" / "archival-research"
sys.path.insert(0, str(ROOT / "scripts"))
import geniza_review as gr


class Review(unittest.TestCase):
    def setUp(self):
        space = TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.path = Path(space.name) / "output.json"
        self.photo = self.path.with_name("original.jpg")
        self.photo.write_bytes(b"original")
        hashes = {}
        for name in ("source", "clean"):
            p = self.path.with_name(name + ".png")
            p.write_bytes(name.encode())
            hashes[name] = gr.digest(p)
        self.obj = {"input": {"sha256": gr.digest(self.photo), "inputs": hashes}, "state": "ok",
                    "lines": [{"source": "אב", "clean": "אב", "changes": []},
                              {"source": "הרב", "clean": "הדב", "changes": [[1, 2, 1, 2]]},
                              {"source": "17", "clean": "117"}]}

    def run_review(self, **opts):
        self.path.write_text(json.dumps(self.obj), "utf-8")
        return gr.review(self.path, **opts)

    def test_differences_and_neighbors(self):
        r = self.run_review(radius=1, original=self.photo, require_views=True)
        self.assertEqual(r["lines_with_differences"], 2)
        self.assertTrue(r["original_checked"])
        line = r["review"][0]
        self.assertEqual(line["inspect_lines"], [1, 2, 3])
        self.assertEqual(line["differences"][0]["source"],
                         {"before": "ה", "reading": "ר", "after": "ב"})
        self.assertEqual(r["review"][1]["differences"][0]["source"]["reading"], "")
        self.assertEqual(len(self.run_review(include_all=True)["review"]), 3)

    def test_failed_run_or_misaligned_strings(self):
        self.obj["state"] = "incomplete"
        with self.assertRaisesRegex(ValueError, "completed"):
            self.run_review()
        self.obj["state"] = "ok"
        self.obj["lines"][1]["changes"] = []
        with self.assertRaisesRegex(ValueError, "offsets"):
            self.run_review()

    def test_changed_view_or_original(self):
        self.photo.write_bytes(b"another photo")
        with self.assertRaisesRegex(ValueError, "original"):
            self.run_review(original=self.photo)
        self.path.with_name("source.png").write_bytes(b"another view")
        with self.assertRaisesRegex(ValueError, "source.png"):
            self.run_review()

    def test_missing_file_is_visible(self):
        self.path.with_name("clean.png").unlink()
        self.assertEqual(self.run_review()["views_checked"]["clean"], "missing")
        with self.assertRaisesRegex(ValueError, "missing"):
            self.run_review(require_views=True)
