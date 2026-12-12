"""Regression checks for the five approved 2024 REST state sequences."""
import csv
import json
import unittest
from pathlib import Path

from scripts.check_cloud_states import check


class NativeStateTests(unittest.TestCase):
    def exports(self, week, expected):
        root = Path(__file__).resolve().parents[1] / 'iterations'
        case, = root.glob(f'2024-*-ww{week}-*')
        check(case)
        directory = case / 'evidence/rest-states'
        states = json.loads((directory / 'states.json').read_bytes())['states']
        self.assertEqual([s['value'] for s in states], expected)
        for index in range(len(states)):
            with (directory / f'{index}.csv').open(encoding='utf-8-sig', newline='') as stream:
                yield list(csv.DictReader(stream))

    def test_periods(self):
        rows = [group[0] for group in self.exports('09', ['P10 Y2022/23', 'P1 Y2022/23', 'P12 Y2022/23'])]
        self.assertEqual([r['Curr Sales'] for r in rows], ['83,475', '44,259', '85,175'])
        for measure in ('Sales', 'Profit', 'Quantity'):
            self.assertEqual(rows[1]['Prev ' + measure], '')
            self.assertEqual(rows[1]['Diff ' + measure + ' %'], '')

    def test_partition(self):
        all_states, other, urgent = [{r['State'] for r in rows} for rows in
                                     self.exports('11', ['All', 'Non-Urgent', 'Urgent'])]
        self.assertEqual((len(all_states), len(other), len(urgent)), (49, 40, 9))
        self.assertEqual(urgent | other, all_states)
        self.assertFalse(urgent & other)

    def test_age_limits(self):
        counts = [{r['最小值 Athletes at Age or Later'] for r in rows}
                  for rows in self.exports('32', [41, 43, 73, 42])]
        self.assertEqual(counts, [{'623'}, {'461'}, {'0'}, {'542'}])

    def test_yearly_comparison(self):
        totals = []
        for rows in self.exports('35', [2021, 2022, 2023, 2024]):
            details = [r for r in rows if r['Row Section'] == '1']
            self.assertEqual((len(rows), len(details), len({r['Sub-Category'] for r in details})), (18, 17, 17))
            comparison = [r['Sales'] for r in rows if r['Sub-Category'] == 'Furnishings']
            self.assertEqual(len(comparison), 2)
            self.assertEqual(comparison[0], comparison[1])
            totals.append(sum(int(r['Sales'].replace(',', '')) for r in details))
        self.assertEqual(totals, [494041, 472992, 613933, 745568])

    def test_medal_ids(self):
        totals = [len({r['ID'] for r in rows}) for rows in
                  self.exports('37', ['Albania', 'USA', 'Great Britain'])]
        self.assertEqual(totals, [2, 126, 65])
