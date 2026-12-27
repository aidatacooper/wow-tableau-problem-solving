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
    assert len(root.findall('.//reference-line'))==2 and root.findall('.//edit-parameter-action')
    colors={val.lower()for mark in root.iter() for val in mark.attrib.values()if val.startswith('#')}
    assert {'#76b7b2','#bab0ac'} <= colors
    actions=root.findall('actions/edit-parameter-action')
    assert len(actions)==2 and all(q.find('activation').get('type')=='on-hover'for q in actions)
    assert root.find('dashboards/dashboard/size').get('maxwidth')=='700'
    totals = defaultdict(lambda:defaultdict(float))
    for sub,order,v in query(raw,'"Sub-Category","Order ID","Sales"'):
        totals[sub][order] += v
    all_sales = defaultdict(float)
    for orders in totals.values():
        for k,v in orders.items():
            all_sales[k] += v
    rows = query(built,'"Product","Rank","Revenue","Orders","Sales"','ORDER BY 1,2')
    for sub,orders in totals.items():
        points = [r for r in rows if r[0]==sub]
        assert len(points)==len(orders)
        cumulative = 0
        for j,(point,v) in enumerate(zip(points,[orders[k] for k in sorted(orders,key=lambda k:(-all_sales[k],k))]),1):
            cumulative += v
            same(point[2],v)
            same(point[3],j/len(orders))
            same(point[4],cumulative/sum(orders.values()))
    sample = min(r[3] for r in rows if r[0]=='Accessories' and r[4]>=.7972212774079328)
    print(f'逐点核对 {len(totals)} 个子类的 {len(rows):,} 个订单组合。配件销售额达到默认约 80% 时订单占比为 {sample:.1%}。')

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
