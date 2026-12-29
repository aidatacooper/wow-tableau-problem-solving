"""Check native workbook structure, packaged data and frozen REST captures separately."""
import csv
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


def rows(name):
    with (OUT / ('cloud-' + name + '.csv')).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def number(text):
    return float(text.replace(',', '').replace('$', '').replace('£', ''))


def verify():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_bytes())
    source, = lock['extracted_data']
    path = CASE / source['file']
    assert digest(path) == source['sha256']
    with TemporaryDirectory() as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')
    result = validate_against_schema(load_workbook_root(PACKAGE))
    assert result.schema_available and not result.errors, result.errors


from collections import defaultdict
from datetime import date, timedelta
from math import isclose
from cwtwb.validator import validate_against_schema, load_workbook_root

TABLE = '"Extract"."Extract"'


def query(conn,fields,tail=''):
    return conn.execute_list_query('SELECT '+fields+' FROM '+TABLE+' '+tail)


def business(root,raw,built):
    vendors=CASE/'inputs/manufacturers.csv'
    assert digest(vendors)=='846441ac61cb9469781e4e5fc474db11440bd4c814d0da3dadc4a2b131935a5d'
    with vendors.open(encoding='utf8') as stream:lookup=dict(list(csv.reader(stream))[1:])
    check=defaultdict(lambda:[0.,0.])
    for r,s,item,p,v in query(raw,'"Region","Sub-Category","Product Name",SUM("Profit"),SUM("Sales")','GROUP BY 1,2,3'):
        for scope in ['All',r]:
            acc=check[scope,s.upper(),lookup.get(item,item).upper()]
            acc[0]+=p
            acc[1]+=v
    records=query(built,'"Region","Sub-Category","Manufacturer","Profit ratio","Sales" ,"Leader","Shade","Standing","Description"')
    assert len(records)==len(check) and sum(r[0]=='All' for r in records)==265
    leaders=defaultdict(list)
    for r,s,m,ratio,sales,leader,shade,standing,desc in records:
        assert bool(leader)==shade.endswith('_top')==bool(standing)
        assert leader in ('',m) and desc.startswith(m+' | '+s)
        assert int(shade.split('_')[0])==max(0,min(100,round(50+50*ratio)))
        p,v=check.pop((r,s,m))
        assert isclose(sales,v) and isclose(ratio,p/v,abs_tol=1e-10)
        leaders[r,s].append((sales,bool(leader)))
    assert len(leaders)==85
    for group in leaders.values():
        assert [v for v,l in group if l]==[max(v for v,l in group)]
    print('265 brands by subcategory, 85 winning groups')


if __name__ == '__main__':
    verify()


# The native-model check above also runs on a fresh isolated rebuild.
if __name__ == '__main__':
    import sys
    from pathlib import Path
    case_dir = Path(__file__).resolve().parent
    if (case_dir / 'evidence/batch-ready.json').exists():
        sys.path.insert(0, str(case_dir.parents[1]))
        from scripts.check_twenty_native import verify_receipt
        verify_receipt(case_dir)
        print('cloud-data passed')
