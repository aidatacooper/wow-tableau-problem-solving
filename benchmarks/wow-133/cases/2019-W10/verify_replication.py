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
    expect = {(state,int(y)):v for state,y,v in query(raw, '''"Abbreviation",
       EXTRACT(YEAR FROM "Order Date"),SUM("Profit")/NULLIF(SUM("Sales"),0)''',
       ''' WHERE EXTRACT(YEAR FROM "Order Date") IN (2017,2018) GROUP BY 1,2''')}
    assert len(expect)==102 and len(root.findall('worksheets/worksheet'))==1
    assert all('{' not in calc.get('formula','') for calc in root.findall('.//calculation'))
    assert any(c.get("caption")=="Tile label" for c in root.iter("column"))
    rows = query(built,'"Code","Prior","Current","Change","Outer","Inner","Row","Column"')
    assert len(rows)==len({(r,c) for *_,r,c in rows})==51
    positions={state:(int(r),int(c)) for state,r,c in query(raw,'"Abbreviation","RowRow","Space"',' GROUP BY 1,2,3')}
    for state,a,b,d,x,y,r,c in rows:
        assert positions[state]==(int(r),int(c))
        for year,v,tone in [(2017,a,x),(2018,b,y)]:
            if v is None:
                assert expect.get((state,year)) is None and tone=='No data'
            else:
                same(v,expect[state,year])
                assert int(tone) == sum(v>=t/4 for t in range(-3,4))
        same(d,(b or 0)-(a or 0))
    print('51 个位置无重叠，102 个年度比例及 51 项变化已复核。' +
          '、'.join(f'{s} {d:+.1%}' for s,a,b,d,*_ in sorted(rows) if s in ('AZ','IL','MI')))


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
