"""Check native workbook structure, packaged data."""
from cwtwb.validator import validate_against_schema
from lxml import etree
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
OUT = CASE / 'outputs'
PACKAGE = OUT / 'replicated-workbook.twbx'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_bytes())
    source, = lock['extracted_data']
    path = CASE / source['file']
    assert digest(path) == source['sha256']
    with TemporaryDirectory(dir=OUT) as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        schema = validate_against_schema(etree.fromstring(z.read('replicated-workbook.twb')))
        assert schema.schema_available and not schema.errors, schema.to_text()
        assert root.find('dashboards/dashboard') is not None
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')

from collections import defaultdict


from math import isclose
from collections import Counter
from datetime import date, timedelta

TABLE = '"Extract"."Extract"'


def business(root, raw, built):
    assert root.find('dashboards/dashboard').get('name') == 'NCAA final'
    assert root.find('worksheets/worksheet/table/panes/pane/mark') is not None
    rows = built.execute_list_query('SELECT * FROM ' + TABLE)
    source = raw.execute_list_query(f'SELECT "Half","Event ID","Score","Event" FROM {TABLE} WHERE "Score" IS NOT NULL')
    scores = {f'{half}-{n:03}':(board,shot) for half,n,board,shot in source}
    cumulative = Counter()
    for team,minute,clock,value,dot,size,shot,play,board,event in sorted(rows,key=lambda r:r[-1]):
        assert scores.pop(event) == (board,shot)
        cumulative[team] += size
        assert value == dot == cumulative[team]
        assert list(map(int,board.split('-'))) == [cumulative['Gonzaga'], cumulative['North Carolina']]
        m,s = map(int,clock.split(':'))
        assert isclose(minute,40-m-s/60)
    assert not scores and cumulative == {'North Carolina':71, 'Gonzaga':65}


if __name__ == "__main__":
    verify()


# Bind the evidence only to the published package. Isolated builds omit the marker.
if __name__ == '__main__':
    from pathlib import Path
    import hashlib
    import json
    case_root = Path(__file__).resolve().parent
    marker = case_root / 'evidence/batch-ready.json'
    print('native-model passed')
    if marker.exists():
        def load_record(path):
            return json.loads(path.read_bytes())

        def fingerprint(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()

        cloud = load_record(case_root / 'evidence/rest.json')
        sha = fingerprint(case_root / 'outputs/replicated-workbook.twbx')
        assert sha == load_record(marker)['sha256'] == cloud['sha256']
        assert cloud['name'].endswith(sha[:16])
        assert cloud['exports'][0]['tag'] == 'default'
        for export in cloud['exports']:
            for kind in ['png', 'csv']:
                entry = export[kind]
                output = case_root / 'outputs' / entry['file']
                assert output.stat().st_size and fingerprint(output) == entry['sha256']
        print('cloud-export passed')
