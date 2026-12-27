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
    assert root.find('dashboards/dashboard').get('name') == 'Product reach by region'
    assert root.find('worksheets/worksheet/table/panes/pane/mark') is not None
    rows = built.execute_list_query('SELECT DISTINCT "Product","Reach","Regions","Weight" FROM ' + TABLE)
    blocks=built.execute_list_query('SELECT "Product", count(*), count(distinct "Vertex"),(max("X")-min("X"))*(max("Y")-min("Y")) FROM '+TABLE+' GROUP BY 1')
    assert len(blocks)==1263 and all(b[1]==b[2]==4 and b[3]>0 for b in blocks)
    footprint = defaultdict(set)
    for r, p in raw.execute_list_query(f'SELECT DISTINCT "Region","Product Name" FROM {TABLE}'):
        footprint[p].add(r)
    assert len(footprint) == len(rows) == 1263
    assert Counter(len(r) for r in footprint.values()) == {1:93,2:238,3:470,4:462}
    for product, reach, regions, weight in rows:
        expected = footprint.pop(product)
        assert weight == 1 and int(reach) == len(expected)
        assert set(regions.split(', ')) == expected
    assert len(root.findall('worksheets/worksheet')) == 4
    assert root.find('.//zone[@type-v2="paramctrl"]') is not None
    assert any('CONTAINS([Regions]' in x.get('formula','') for x in root.findall('.//calculation'))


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
