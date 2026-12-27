"""Check the public snapshot without accessing data, Desktop or Cloud."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "benchmarks/wow-133"


class BenchmarkTests(unittest.TestCase):
    def test_scope(self):
        index = json.loads((ROOT / "index.json").read_bytes())
        self.assertEqual(len(index), 133)
        self.assertEqual(set(index), {p.name for p in (ROOT / "cases").iterdir() if p.is_dir()})
        excluded = {"2017-W42", "2026-W31", "2026-W35"}
        for key, row in index.items():
            self.assertEqual(row["review"], "excluded" if key in excluded else "passed")
            self.assertRegex(row["reviewed_twbx_sha256"], "^[a-f0-9]{64}$")
            self.assertTrue(row["challenge"].startswith("https://"))

    def test_sources(self):
        for key, row in json.loads((ROOT / "index.json").read_bytes()).items():
            with self.subTest(case=key):
                folder = ROOT / "cases" / key
                for name in ("build_replication.py", "verify_replication.py", "inputs/source-lock.json"):
                    data = (folder / name).read_bytes().replace(b"\r\n", b"\n")
                    self.assertEqual(hashlib.sha256(data).hexdigest(), row["files"][name])
                    if name.endswith(".py"):
                        compile(data, name, "exec")
                meta = json.loads((folder / "inputs/source-lock.json").read_bytes())
                self.assertTrue(meta["extracted_data"])
                for item in meta["extracted_data"] + meta.get("derived_data", []):
                    path = Path(item["file"]).relative_to("inputs")
                    self.assertNotIn("..", path.parts)
                    self.assertNotIn(path.suffix.lower(), {".twb", ".twbx"})
                    self.assertRegex(item["sha256"], "^[a-f0-9]{64}$")
