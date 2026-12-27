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
    marks(root,'Pie','Text')
    controls(root,'Sub-Category')
    assert len(root.xpath('//worksheets/worksheet/table/cols[contains(text(),"State")]'))==7
    assert len(root.xpath('//worksheets/worksheet//mark[@class="Pie"]'))==7
    amounts=defaultdict(float)
    groups=defaultdict(float)
    totals=defaultdict(float)
    cat={}
    for state,c,s,v in query(raw,'SELECT * FROM @table'):
        amounts[state,s]+=v
        groups[state,c]+=v
        totals[state]+=v
        cat[s]=c
    rows=query(built,'SELECT * FROM @table')
    assert len(rows)==17*49*3
    assert len(root.xpath('//encodings/wedge-size[contains(@column,"sum:Sales")]'))==7
    for chosen,state,band,k,label,tone,sales,total,share,zero,description in rows:
        assert int(band)==sorted(totals).index(state)//7
        assert isclose(total,totals[state])
        if k=='1':
            check=amounts[state,chosen]
            assert label==chosen
        elif k=='2':
            check=groups[state,cat[chosen]]-amounts[state,chosen]
            assert label=='Rest of '+cat[chosen]
        else:
            check=totals[state]-groups[state,cat[chosen]]
        assert isclose(sales,check,abs_tol=1e-7) and isclose(share,check/total,abs_tol=1e-9)
    print('Accessories share',[(s,amounts[s,'Accessories']/totals[s]) for s in ('Alabama','California','North Dakota')])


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
