"""Check native workbook structure, packaged data and frozen REST captures separately."""
import csv
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from lxml import etree as ET
from cwtwb.validator import validate_against_schema
from math import isclose
from collections import defaultdict
from datetime import date,timedelta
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
    with TemporaryDirectory() as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        schema = validate_against_schema(root)
        assert not schema.errors, schema.errors[:3]
        assert root.find('dashboards/dashboard') is not None
        assert root.find('worksheets/worksheet') is not None
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')

def query(db, expression):
    return db.execute_list_query(expression.replace('@table', '"Extract"."Extract"'))


def marks(root, *kinds):
    present = set(root.xpath('//worksheets/worksheet//mark/@class'))
    assert set(kinds) <= present, present


def controls(root, *fields):
    assert len(root.xpath('//dashboard//zone[@type-v2="paramctrl"]')) >= len(fields)
    for field in fields:
        assert root.xpath('//datasource[@name="Parameters"]/column[@caption=$p or @name=$n]', p=field, n='['+field+']'), field


def business(root,raw,built):
    marks(root,'Line','Text')
    assert root.xpath('//encodings/path[contains(@column,"none:Path:nk")]')
    assert 'on-hover' in ET.tostring(root,encoding='unicode')
    v=defaultdict(lambda:[0.,0.,set()])
    for sub,sale,profit,customer in query(raw,'SELECT "Sub-Category","Sales","Profit","Customer Name" FROM @table'):
        v[sub][0]+=sale
        v[sub][1]+=profit
        v[sub][2].add(customer)
    metrics={k:(a,b/a,len(c)) for k,(a,b,c) in v.items()}
    lows=list(map(min,zip(*metrics.values())))
    highs=list(map(max,zip(*metrics.values())))
    assert round(highs[0])==330007 and highs[2]==650 and lows[2]==64
    rows=query(built,'SELECT * FROM @table')
    formulas=str([x.get('formula') for x in root.iter('calculation')])
    assert 'WINDOW_MAX' in formulas and 'WINDOW_MIN' in formulas and 'FIXED' not in formulas
    assert len(rows)==57
    for sub,c,sales,ratio,n,k,y,idx in rows:
        idx=int(idx)
        if c=='Axis':
            assert y==idx and idx in (0,1)
            continue
        assert all(isclose(u,w) for u,w in zip(metrics[sub],(sales,ratio,n)))
        position=[(x-l)/(h-l) for x,l,h in zip(metrics[sub],lows,highs)]
        assert k==idx and isclose(y,position[k],abs_tol=1e-9)
        assert c==['High sales','High profit ratio','High customers'][position.index(max(position))]
    print('Range',lows,highs)


if __name__ == '__main__':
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
