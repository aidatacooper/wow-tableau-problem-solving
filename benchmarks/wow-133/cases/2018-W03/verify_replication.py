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
    from collections import defaultdict
    marks(root,'Area','Text')
    controls(root,'Target Date')
    size,=root.xpath('//dashboard/size')
    assert [size.get(x) for x in ('sizing-mode','minwidth','maxwidth','minheight','maxheight')]==['range','400','650','600','600']
    assert len(root.xpath('//datasource[@name="Parameters"]/column/members/member'))==48
    assert root.xpath('//encoding[@synchronized="true"]')
    assert len(root.xpath('//reference-line'))==1
    assert 'WINDOW_SUM' in str([x.get('formula') for x in root.iter('calculation')])
    monthly={(c,int(y)*12+int(m)):amt for c,y,m,amt in query(raw,'SELECT "Category",EXTRACT(YEAR FROM "Order Date"),EXTRACT(MONTH FROM "Order Date"),SUM("Sales") FROM @table GROUP BY 1,2,3')}
    rows=query(built,'SELECT * FROM @table')
    assert len(rows)==150 and len(monthly)==144
    assert all(isclose(v,monthly[c,d.year*12+d.month]) if d.year<2018 else v is None for c,d,v in rows)
    series=defaultdict(float)
    for c,d,v in rows:series[c,d.year*12+d.month]=v or 0
    target=2016*12+2
    example={c:round(sum(series[c,target-k] for k in range(3))/1000,1) for c,_ in monthly}
    assert example=={'Technology':53.5,'Office Supplies':28.3,'Furniture':34.6}
    print(example)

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
