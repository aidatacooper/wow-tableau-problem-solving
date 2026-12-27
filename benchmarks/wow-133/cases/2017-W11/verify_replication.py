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


def business(root,raw,built):
    from datetime import date,timedelta
    assert root.find('dashboards/dashboard').get('name')=='Dow Jones calendar'
    assert root.find('.//mark[@class="GanttBar"]') is not None
    data=built.execute_list_query('SELECT * FROM '+TABLE)
    values={str(dt):change for dt,change in raw.execute_list_query('SELECT * FROM '+TABLE)}
    assert len(data)==len(values)==2349
    def first_sunday_week(d):
        sunday=d-timedelta(days=d.isoweekday()%7)
        return (sunday-date(d.year,1,1)).days//7+(1 if date(d.year,1,1).isoweekday()==7 else 2)
    stamps=[date.fromisoformat(d) for d in values]
    first={m:min(first_sunday_week(d) for d in stamps if d.month==m) for m in range(1,13)}
    headers=Counter()
    for yr,month,week,dayid,day,dt,change,movement,col,q,weekday,floor,span,top in data:
        d=date.fromisoformat(dt)
        assert int(dayid)==d.isoweekday()<=5 and weekday==d.strftime('%a')
        assert d.strftime('%B')==month and int(day)==d.day and int(yr)==d.year
        assert int(col)==(d.month-1)%3+1 and q=='Q'+str((d.month-1)//3+1)
        assert floor==5-week and span==1.0
        assert week==first_sunday_week(d)-first[d.month]
        if top is not None:
            assert top==8.0 and weekday=='Wed'
            headers[yr,month]+=1
        v=values.pop(dt)
        if v is None:assert change is None and movement=='No quote'
        else:
            assert isclose(change,v)
            assert ('fall' in movement.lower())==(v<-.25)
    assert len(headers)==108 and set(headers.values())=={1}
    assert len(root.findall('worksheets/worksheet'))==1
    assert root.find('./dashboards/dashboard/size').get('maxwidth')=='600'
    assert root.find('./dashboards/dashboard/size').get('maxheight')=='800'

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
