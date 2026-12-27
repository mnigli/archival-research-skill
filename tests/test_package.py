import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "archival-research"


class Distribution(unittest.TestCase):
    def test_relative_links(self):
        for path in [ROOT / "README.md", *SKILL.rglob("*.md")]:
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text("utf-8")):
                if not link.startswith("https://"):
                    target = (path.parent / link).resolve()
                    self.assertTrue(target.is_relative_to(ROOT) and target.is_file(), link)

    def test_cli_from_arbitrary_directory(self):
        def run(name, *args):
            cmd = [sys.executable, "-B", str(SKILL / "scripts" / name), *args]
            return json.loads(subprocess.check_output(cmd, cwd=ROOT / "tests"))

        case = run("crosscheck.py", str(SKILL / "references" / "example.json"))
        self.assertEqual(case["focus"], "A1")
        data = run("surnames.py", "גולדשטיין", "Goldstein", "--languages", "he,yi,pl,de,en,ru,lt")
        self.assertTrue({"Goldsztajn", "Goldsztejn", "Гольдштейн"} <=
                        {r["query"] for r in data["queries"]})
