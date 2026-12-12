"""Guard the five new deliveries and their production Tableau REST evidence."""
import hashlib
import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    '2025-07-26-ww30-highlight-a-treemap': {'pSubCat': 'Phones'},
    '2026-06-07-ww22-super-bowl-performance-gantt': {},
    '2026-11-06-ww44-map-layer-bar-chart': {},
    '2026-11-20-ww46-clustered-bar-chart': {'Year': '2025'},
    '2026-12-11-ww49-christmas-tree-farm-scaffold': {'pMetric': 'Sales'},
}


class NewNativeCases(unittest.TestCase):
    def test_distinct_sources_and_hash_bound_exports(self):
        articles = set()
        hashes = set()
        for folder, alternate in EXPECTED.items():
            with self.subTest(folder=folder):
                case = ROOT / 'iterations' / folder
                meta = yaml.safe_load((case / 'case.yaml').read_bytes())
                articles.add(meta['source']['article']['url'])
                evidence = json.loads((case / 'evidence/rest.json').read_bytes())
                hashes.add(evidence['author_sha256'])
                self.assertEqual(evidence['author_sha256'], meta['source']['workbook']['sha256'])
                package = case / meta['artifacts']['primary_workbook']
                self.assertEqual(evidence['sha256'], hashlib.sha256(package.read_bytes()).hexdigest())
                self.assertFalse(evidence['browser_interaction_executed'])
                views = evidence['exports']
                self.assertEqual([v['filters'] for v in views if v['role'] == 'author'], [{}])
                self.assertEqual([v['filters'] for v in views if v['role'] == 'replica'],
                                 [{}, alternate] if alternate else [{}])
                for view in views:
                    for entry in [view['png'], view['csv'], *view.get('sheets', {}).values()]:
                        content = (case / 'outputs' / entry['file']).read_bytes()
                        self.assertEqual(hashlib.sha256(content).hexdigest(), entry['sha256'])
        self.assertEqual(len(articles), 5)
        self.assertEqual(len(hashes), 5)
