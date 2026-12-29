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
        self.assertEqual(len(selected), 50)
        self.assertEqual(sum(len(c["cloud"]) for c in index["cases"].values()), 52)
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

    def test_rebuild_ledger_and_supplemental_evidence(self):
        with (ROOT / "coverage.csv").open(encoding="utf8", newline="") as f:
            expected = {r["case"]: r["result"] for r in csv.DictReader(f) if r["result"] != "none"}
        with (ROOT / "rebuilds.csv").open(encoding="utf8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 510)
        self.assertEqual({r["case"]: r["result"] for r in rows}, expected)
        extra = json.loads((ROOT / "supplemental.json").read_bytes())
        self.assertEqual(len(extra), 7)
        self.assertEqual(set(extra), {k for k, v in expected.items() if v == "supplemental"})
        pin = json.loads((ROOT / "results.json").read_bytes())["sdk_commit"]
        self.assertRegex(pin, r"^[a-f0-9]{40}$")
        for r in rows:
            k = r["case"]
            for key in ("builder_sha256", "verifier_sha256", "local_twbx_sha256"):
                self.assertRegex(r[key], r"^[a-f0-9]{64}$")
            if k in extra:
                self.assertTrue(extra[k]["passed"])
                self.assertEqual(extra[k]["artifact"], r["local_twbx_sha256"])
                self.assertEqual(extra[k]["verifier_after"], r["verifier_sha256"])
            if r["result"] == "modernized":
                lock = json.loads((ROOT / "cases" / k / "replay.json").read_bytes())
                self.assertEqual(r["sdk_commit"], pin)
                self.assertEqual(r["builder_sha256"], lock["sources"]["build_replication.py"])
                self.assertEqual(r["verifier_sha256"], lock["sources"]["verify_replication.py"])

    def test_browser_evidence_coverage(self):
        results = json.loads((ROOT / "results.json").read_bytes())["cases"]
        with (ROOT / "browser.csv").open(encoding="utf8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), len(results))
        self.assertEqual({r["case"] for r in rows}, set(results))
        for row in rows:
            case = row["case"]
            self.assertEqual(row["workbook_sha256"], results[case]["workbook_sha256"])
            self.assertRegex(row["manifest_sha256"], "^[a-f0-9]{64}$")
            self.assertEqual(int(row["views"]), len(results[case]["cloud"]) + (case == "2022-W49"))
            self.assertGreaterEqual(int(row["actions"]), int(row["views"]))
            self.assertGreater(int(row["frames"]), int(row["actions"]))
            self.assertEqual(int(row["downloads"]), 3 if case == "2022-W19" else 0)
            self.assertTrue(row["observed"].strip())
        self.assertEqual(sum(r["revised"] == "yes" for r in rows), 8)
        self.assertEqual(sum(int(r["frames"]) for r in rows), 411)
        self.assertEqual(sum(int(r["actions"]) for r in rows), 305)

    def test_browser_evidence_rejects_stale_assets(self):
        import io
        import zipfile

        check = runpy.run_path(str(ROOT / "verify_browser.py"))["check_browser"]
        frame = {"id": "a", "view": "main", "action": ["hover"], "png": sha256(b"image").hexdigest()}
        manifest = json.dumps({"case": "demo", "workbook_sha256": "a" * 64,
                               "featured": "a", "frames": [frame], "downloads": []}).encode()
        row = dict(case="demo", workbook_sha256="a" * 64, manifest_sha256=sha256(manifest).hexdigest(),
                   frames="1", views="1", actions="1", downloads="0")
        for image in (b"image", b"other"):
            with zipfile.ZipFile(io.BytesIO(), "w") as archive:
                archive.writestr("Browser/demo/manifest.json", manifest)
                archive.writestr("Browser/demo/a.png", image)
                if image == b"image":
                    check(archive, row)
                else:
                    with self.assertRaisesRegex(ValueError, "a.png"):
                        check(archive, row)
                with self.assertRaisesRegex(ValueError, "Wrong package"):
                    check(archive, dict(row, workbook_sha256="b" * 64))
                with self.assertRaisesRegex(ValueError, "manifest.json"):
                    check(archive, dict(row, manifest_sha256="c" * 64))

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
