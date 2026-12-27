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


from math import hypot,atan2,isclose,tau


def business(root,raw,built):
    marks(root,'Line')
    assert root.xpath('//encodings/path[contains(@column,"none:End:nk")]')
    expected=defaultdict(lambda:defaultdict(float))
    for d,segment,amount in query(raw,"""SELECT "Order Date","Segment","Sales" FROM @table WHERE "Table Name"='Orders$'"""):
        if d.year==2017:
            expected[int(date(d.year,d.month,d.day).strftime('%U'))][segment]+=amount
    observed=defaultdict(dict)
    for wk,segment,endpoint,x,y,share,amount,radius in query(built,'SELECT * FROM @table'):
        w=int(wk[-2:])
        assert isclose(radius,hypot(x,y))
        assert isclose(atan2(x,y)%tau,(w-1)*tau/len(expected),abs_tol=1e-9)
        assert isclose(amount,expected[w][segment],abs_tol=1e-9)
        assert isclose(share,amount/sum(expected[w].values()))
        observed[w][segment,int(endpoint)]=radius
    assert len(observed)==len(expected)==52
    for w,track in observed.items():
        r=1.
        for s in ('Corporate','Consumer','Home Office'):
            assert isclose(track[s,0],r)
            r+=expected[w][s]/sum(expected[w].values())
            assert isclose(track[s,1],r)
            r+=.15
        assert isclose(r,2.45)
    print('Weeks',len(observed),dict(expected[1]))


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
