"""Recalculate business measures from locked inputs and test the actual packaged model."""
from pathlib import Path
from collections import defaultdict, Counter
from datetime import date, timedelta
import json
from hashlib import sha256
from math import isclose
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from tableauhyperapi import Connection, HyperProcess, Telemetry
from cwtwb.validator import validate_against_schema, load_workbook_root

ROOT = Path(__file__).resolve().parent
PACKAGE = ROOT / 'outputs/replicated-workbook.twbx'
TABLE = '"Extract"."Extract"'


def query(conn, fields, tail=''):
    return conn.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def same(a, b):
    assert isclose(a, b, rel_tol=1e-8, abs_tol=1e-8), (a, b)


def verify():
    source, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / source['file']
    assert sha256(path.read_bytes()).hexdigest() == source['sha256']
    result = validate_against_schema(load_workbook_root(PACKAGE))
    assert result.schema_available and not result.errors, result.errors
    with TemporaryDirectory() as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert root.findall('dashboards/dashboard') and root.findall('worksheets/worksheet')
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)



def business(root, raw, built):
    end = query(raw,'MAX("Order Date")')[0][0]
    assert (end.year,end.month,end.day)==(2018,6,26)
    direct=query(raw,'"Order Date","Segment","Sub-Category","Sales"','ORDER BY 1,2,3,4')
    model=query(built,'*','ORDER BY 1,2,3,4')
    assert len(direct)==len(model) and len(model)>0
    for (d,a,b,x),(t,c,e,y) in zip(direct,model):
        assert (str(d)[:10],a,b)==(str(t)[:10],c,e)
        same(x,y)
    formulas=' '.join(x.get('formula','') for x in root.iter('calculation'))
    assert all(x in formulas for x in ['TODAY()', 'DATEADD','DATETRUNC','FIXED','-120','-17'])
    assert len(root.findall('./worksheets/worksheet'))==5
    assert root.find('.//toggle-action') is not None
    assert len(root.findall('.//zone[@type-v2="paramctrl"]'))==4
    totals = {}
    for p in ['year','quarter','month']:
        for d,seg,sub,v in query(raw,f'''DATE_TRUNC('{p}',"Order Date"),"Segment","Sub-Category",SUM("Sales")''','GROUP BY 1,2,3'):
            for a in ['All Segments',seg]:
                for b in ['All Sub-Categories',sub]:
                    key = (p[0].upper()+'TD',d.year,d.month,a,b)
                    totals[key] = totals.get(key,0)+v
    for period,month in [('YTD',1),('QTD',4),('MTD',6)]:
        for seg in {x[1] for x in model}|{'All Segments'}:
            for cat in {x[2] for x in model}|{'All Sub-Categories'}:
                value=sum(v for d,a,b,v in model if d.year==2018 and d.month>=month and seg in (a,'All Segments') and cat in (b,'All Sub-Categories'))
                same(value,totals.get((period,2018,month,seg,cat),0))
    print('216 year/quarter/month selections compared to source')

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
