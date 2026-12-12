"""Verify saved Tableau REST exports without treating them as browser actions."""
import argparse
import csv
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(case):
    folder = case / 'evidence' / 'rest-states'
    data = json.loads((folder / 'states.json').read_bytes())
    if data['sha256'] != digest(case / 'outputs' / 'replicated-workbook.twbx'):
        raise ValueError(f'{case.name}: workbook changed')
    if data['browser_interaction_executed'] is not False or len(data['states']) < 2:
        raise ValueError('Expected multiple REST states')
    seen = {}
    for index, state in enumerate(data['states']):
        for suffix in ('png', 'csv'):
            path = folder / f'{index}.{suffix}'
            if digest(path) != state[suffix]:
                raise ValueError(f'{path}: hash mismatch')
        with (folder / f'{index}.csv').open(encoding='utf-8-sig', newline='') as source:
            rows = list(csv.DictReader(source))
        if not rows or len(rows) != state['rows']:
            raise ValueError(f'{case.name}: unexpected row count')
        if any(state['png'] == image and state['value'] != value for image, value in seen.items()):
            raise ValueError(f'{case.name}: identical images for different selections')
        seen[state['png']] = state['value']
        if data['field'] in rows[0] and {row[data['field']] for row in rows} != {str(state['value'])}:
            raise ValueError(f'{case.name}: filter not applied')
    print(case.name, data['field'], len(data['states']), 'REST states verified')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases', type=Path, nargs='+')
    for case in parser.parse_args().cases:
        check(case)
