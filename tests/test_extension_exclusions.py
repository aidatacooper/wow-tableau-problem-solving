import unittest
from scripts.refresh_unsolved_posts import backlog, exclusions, url_key


class ExtensionExclusions(unittest.TestCase):
    def test_known_challenges_are_out_of_scope(self):
        rules = exclusions()
        self.assertTrue({'2024-W39', '2024-W42', '2026-W03', '2026-W12', '2026-W17'}
                        <= {row['case'] for row in rules.values()})
        self.assertNotIn('2025-W13', {row['case'] for row in rules.values()})
        pending, counts = backlog()
        self.assertFalse(set(rules).intersection(url_key(p['link']) for p in pending))
        self.assertEqual(counts['excluded_articles'], len(rules))
        self.assertEqual(counts['articles'], counts['solved_articles'] + len(pending) + len(rules))
