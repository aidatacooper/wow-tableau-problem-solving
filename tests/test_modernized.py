"""Offline checks for the source-only replay pack."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1] / "benchmarks" / "modernized"


class ModernizedTests(unittest.TestCase):
    def test_catalogue_and_pinned_replays(self):
        index = json.loads((ROOT / "results.json").read_bytes())
        with (ROOT / "coverage.csv").open(encoding="utf8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 511)
        self.assertEqual(len({row["case"] for row in rows}), len(rows))
        selected = {row["case"] for row in rows if row["result"] == "modernized"}
        self.assertEqual(set(index["cases"]), selected)
        self.assertEqual(len(selected), 47)
        self.assertEqual(sum(len(c["cloud"]) for c in index["cases"].values()), 49)
        for row in rows:
            if row["result"] != "none":
                self.assertRegex(row["baseline_sha256"], "^[a-f0-9]{64}$")
        for k, item in index["cases"].items():
            self.assertEqual(item["desktop"], "LOADED")
            for view in item["cloud"]:
                self.assertEqual(view["png"], view["repeat"])
            folder = ROOT / "cases" / k
            lock = json.loads((folder / "replay.json").read_bytes())
            self.assertTrue(lock["files"])
            for name, digest in lock["sources"].items():
                file = folder / name
                self.assertEqual(sha256(file.read_bytes()).hexdigest(), digest, file)
                if file.suffix == ".py":
                    compile(file.read_bytes(), name, "exec")
            for name in [*lock["sources"], *lock["files"]]:
                self.assertNotIn(Path(name).suffix.lower(), (".twb", ".twbx"))
                self.assertTrue((folder / name).resolve().is_relative_to(folder.resolve()))

    def test_no_escape_or_unverified_data(self):
        module = runpy.run_path(str(ROOT / "replay.py"))
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw = base / "raw"
            work = base / "build"
            raw.mkdir()
            (raw / "orders.hyper").write_bytes(b"test")
            for name in ("../outside", "source.TWBX", "source.twb"):
                with self.assertRaises(ValueError):
                    module["checked_path"](raw, name)
            with self.assertRaises(ValueError):
                module["copy_verified"](raw, work, {"orders.hyper": "0" * 64})
            with self.assertRaises(ValueError):
                module["validate"](self._invalid_archive(base))

    @staticmethod
    def _invalid_archive(base):
        import zipfile
        path = base / "bad.twbx"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("first.twb", b"")
            z.writestr("second.twb", b"")
        return path
