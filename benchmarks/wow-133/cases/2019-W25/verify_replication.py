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
    columns = '''SUM("Sales"),SUM("Profit"),SUM("Profit")/SUM("Sales"),AVG("Discount"),SUM("Quantity")'''
    names = ['Sales','Profit','Profit Ratio','Discount','Quantity']
    dates = {(d.year,d.month):v for d,*v in query(raw,'''DATE_TRUNC('month',"Order Date"),'''+columns,'GROUP BY 1')}
    annual = {y:v for y,*v in query(raw,'EXTRACT(YEAR FROM "Order Date"),'+columns,'GROUP BY 1')}
    y = max(annual)
    rows = query(built,'*')
    assert len(rows)==len(dates)*5 and {w.get('name') for w in root.findall('worksheets/worksheet')}=={'Annual totals','Annual change','History','Guide','Active metric'}
    assert root.find('.//toggle-action') is not None
    assert len(root.findall('.//edit-parameter-action'))==2
    for k,d,v,last,label,cur,prev,rate,*_ in rows:
        j = names.index(k)
        same(cur,annual[y][j])
        same(prev,annual[y-1][j])
        same(rate,(cur-prev)/abs(prev))
        same(v,dates[d.year,d.month][j])
        assert (last is not None)==((d.year,d.month) in sorted(dates)[-12:])
        vals = [t[j] for t in dates.values()]
        assert bool(label)==(v in [min(vals),max(vals)] or isclose(v,min(vals)) or isclose(v,max(vals)))
    print(f'核对 {len(rows)} 个月度指标、5 项年度合计与同比。{int(y)} 年销售额 £{annual[y][0]:,.0f}，利润 £{annual[y][1]:,.0f}。')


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
