"""Offline reconciliation of the SDK replay, Cloud comparisons and source locks."""

from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1] / "benchmarks" / "modernized"
HISTORY = ROOT / "history"


def load(path):
    return json.loads(path.read_bytes())


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        records = list(csv.DictReader(stream))
    by_id = {row["case"]: row for row in records}
    if len(records) != len(by_id):
        raise ValueError(f"duplicate case in {path}")
    return by_id


class HistoryTests(unittest.TestCase):
    def test_one_sdk_for_all_historical_records(self):
        pin = load(ROOT / "results.json")["sdk_commit"]
        old = rows(ROOT / "rebuilds.csv")
        cases = rows(HISTORY / "rechecks.csv")
        self.assertEqual(len(cases), 351)
        self.assertEqual(len({v["post_id"] for v in cases.values()}), len(cases))
        self.assertEqual(Counter(v["catalogue"] for v in cases.values()),
                         {"accepted": 170, "verified": 122, "historical": 10, "unlisted": 49})
        self.assertEqual(Counter(v["run"] for v in cases.values()), {"existing": 87, "rebuilt": 264})
        extras = load(HISTORY / "supplemental.json")
        self.assertEqual(set(extras), {"2019-W34", "2019-W51", "2021-W46"})
        self.assertEqual({k for k, row in cases.items() if row["validation"] == "supplemental"}, set(extras))
        for key, row in cases.items():
            with self.subTest(case=key):
                self.assertEqual(row["sdk_commit"], pin)
                self.assertEqual(row["builder_sha256"], old[key]["builder_sha256"])
                self.assertEqual(row["run"] == "existing", old[key]["sdk_commit"] == pin)
                for field in ("local_twbx_sha256", "builder_sha256", "verifier_sha256"):
                    self.assertRegex(row[field], "^[a-f0-9]{64}$")
                    if row["run"] == "existing":
                        self.assertEqual(row[field], old[key][field])
                if key in extras:
                    check = extras[key]
                    self.assertEqual(check["commit"], pin)
                    self.assertEqual(check["sha256"], row["local_twbx_sha256"])
                    self.assertEqual(check["verifier"], row["verifier_sha256"])
                    self.assertEqual(check["schema_errors"], 0)
                else:
                    self.assertEqual(row["validation"], "standard")
        self.assertNotEqual(extras["2019-W51"]["unchanged_exit"], 0)
        deltas = extras["2019-W51"]["differences"]
        self.assertEqual(len(deltas), 3)
        for _, actual, expected, delta in deltas:
            self.assertEqual(round(actual, 2), round(expected, 2))
            self.assertEqual(abs(actual - expected), delta)
            self.assertLessEqual(delta, 1e-9)

    def test_constant_lines_alternates(self):
        history = rows(HISTORY / "rechecks.csv")
        examples = load(HISTORY / "constants.json")
        self.assertEqual({k for k, row in history.items() if row["alternate"]}, set(examples))
        self.assertEqual(set(examples), {"2017-W23", "2019-W39", "2020-W01", "2025-W02"})
        self.assertEqual(sum(x["removed_calculations"] for x in examples.values()), 14)
        self.assertEqual(sum(x["reference_lines"] for x in examples.values()), 15)
        for key, record in examples.items():
            folder = ROOT / "cases" / key
            lock = load(folder / "replay.json")
            self.assertTrue(lock["files"])
            for name, expected in lock["sources"].items():
                path = folder / name
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), expected)
                if path.suffix == ".py":
                    compile(path.read_bytes(), name, "exec")
            self.assertEqual(record["builder"], lock["sources"]["build_replication.py"])
            self.assertEqual(record["verifier"], lock["sources"]["verify_replication.py"])
            self.assertEqual(record["control"]["artifact"], history[key]["local_twbx_sha256"])
            for version in ("control", "candidate"):
                package = record[version]
                self.assertEqual(package["desktop"], "LOADED")
                self.assertEqual(package["image"], package["repeat"])
            self.assertEqual(record["pixel_changes"], 145 if key == "2025-W02" else 0)
            self.assertTrue(record["steps"])
            for receipt in record["steps"].values():
                for value in receipt.values():
                    self.assertRegex(value, "^[a-f0-9]{64}$")
        pairs = [pair for case in examples.values() for pair in case["comparisons"].values()]
        self.assertEqual(len(pairs), 16)
        self.assertEqual(sum(r["rows"] for r in pairs), 13149)
