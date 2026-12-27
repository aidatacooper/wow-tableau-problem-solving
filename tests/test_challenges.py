"""Offline regressions for challenge discovery and source reconciliation."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import challenge_sources as feeds
from scripts import refresh_challenges as catalog
from scripts.case_intake import from_catalogue


def post(i):
    return dict(
        id=i,
        date="2026-06-04T12:00:00",
        title={"rendered": "Week 23 &amp; more"},
        link=f"https://www.workout-wednesday.com/task{i}/",
    )


def blog(*links):
    return feeds.compact(
        "donna",
        dict(
            post(2),
            link="https://donnacoles.home.blog/example/",
            content={"rendered": "".join(f'<a href="{s}">link</a>' for s in links)},
        ),
    )


class Challenges(unittest.TestCase):
    def setUp(self):
        self.rules = dict(case={}, donna={}, review={}, non_challenge=[], exclude={})
        self.wow = [feeds.compact("wow", post(i)) for i in (1, 2)]

    def test_pagination(self):
        rows = feeds.fetch(
            "wow",
            lambda url: (
                101,
                2,
                [post(i) for i in (range(100) if url.endswith("page=1") else [100])],
            ),
        )
        self.assertEqual(len(rows), 101)
        self.assertEqual(rows[0]["title"], "Week 23 & more")

    def test_duplicate_truncated_or_shifting_feed(self):
        for response in [(2, 1, [post(1), post(1)]), (2, 1, [post(1)]), (3, 2, [post(1)])]:
            with self.assertRaises(ValueError):
                feeds.fetch("wow", lambda _: response)

    def test_dated_link_preserves_distinct_challenges(self):
        article = blog(
            "https://workout-wednesday.com/2026/06/04/task2/?a=b",
            "https://public.tableau.com/views/Test/View?token=discard",
        )
        rows, checks = catalog.reconcile(self.wow + [article], self.rules, [])
        self.assertFalse(checks)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["donna"], article["url"])
        self.assertNotIn("token", rows[0]["public_views"])
        self.assertFalse(rows[1]["donna"])
        self.assertEqual(rows[1]["status"], "unlisted")

    def test_ambiguous_or_foreign_references_never_assigned(self):
        for article in [blog(*(p["url"] for p in self.wow)), blog("https://example.org/task1")]:
            rows, checks = catalog.reconcile(self.wow + [article], self.rules, [])
            self.assertTrue(checks)
            self.assertFalse(any(row["donna"] for row in rows))

    def test_id_url_conflict(self):
        r = [("test", dict(url=self.wow[0]["url"], wordpress_post_id=2), "verified", None)]
        rows, checks = catalog.reconcile(self.wow, self.rules, r)
        self.assertTrue(checks)
        self.assertFalse(any(row["records"] for row in rows))

    def test_unchanged_new_changed_missing(self):
        self.assertFalse(catalog.delta(self.wow, self.wow))
        self.assertEqual(catalog.delta(self.wow[:1], self.wow)[0][0], "new")
        self.assertEqual(
            catalog.delta(self.wow, [self.wow[0], dict(self.wow[1], title="edit")])[0][0], "updated"
        )
        with self.assertRaises(ValueError):
            catalog.delta(self.wow, self.wow[1:])

    def test_failed_second_source_keeps_last_snapshot(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "sources.jsonl"
            previous = feeds.encode(self.wow + [blog()])
            base.write_bytes(previous.encode())
            with (
                patch("sys.argv", ["refresh", "--out", tmp]),
                patch.object(catalog, "fetch", side_effect=[self.wow, TimeoutError()]),
                self.assertRaises(TimeoutError),
            ):
                catalog.main()
            self.assertEqual(base.read_bytes(), previous.encode())

    def test_known_source_collisions_and_offline_lookup(self):
        raw = feeds.decode(catalog.SNAPSHOT / "sources.jsonl")
        rules = catalog.read(catalog.ROOT / "challenges/mappings.json")
        rows, _ = catalog.reconcile(raw, rules, catalog.evidence())
        cases = {r["post_id"]: r for r in rows}
        self.assertEqual(len(cases), len(rows))
        self.assertIn("2017-W36=", cases[15003]["records"])
        self.assertIn("2017-W36-disney=", cases[15009]["records"])
        self.assertNotIn("wow-2026-ww32", cases[21987]["records"])
        self.assertIn("wow-2026-ww32", cases[22440]["records"])
        self.assertEqual(cases[23328]["status"], "accepted")
        self.assertIn("lets-build-a-customer-profile", cases[23328]["donna"])
        path = catalog.SNAPSHOT / "challenges.csv"
        for ref in ["23328", cases[23328]["official"], cases[23328]["donna"]]:
            self.assertEqual(from_catalogue(ref, path)["post_id"], "23328")
