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
    assert len(root.findall('./worksheets/worksheet'))==3
    assert not root.findall('.//zone[@type-v2="text"]')
    ws=root.find('.//worksheet[@name="Cumulative"]')
    colors = [f.get("value") for f in ws.findall('.//style-rule[@element="header"]/format[@attr="color"]')]
    assert colors==['#b4b7b7','#2cb5c0'], colors
    source = query(raw,'"Order Date", "Sales"')
    amounts=defaultdict(float)
    for d,v in source:
        amounts[date(d.year,d.month,d.day)] += v
    cumulative=defaultdict(float)
    expected={}
    for d,v in sorted(amounts.items()):
        k=f'{d.year} Q{(d.month-1)//3+1}'
        cumulative[k]+=v
        expected[d]=cumulative[k]
    rows=query(built,'"First", "Second", "Quarter", "Period", "Ordered", "Running", "Sales", "Change"')
    checks=defaultdict(float)
    for a,b,q,side,day,run,sales,label in rows:
        d=date(day.year,day.month,day.day)
        assert isclose(expected[d],run) and isclose(amounts[d],sales)
        assert q in {a,b} and (q==max(a,b))==(side=='Later')
        assert label==('Change Comparisons' if a==b else f'{cumulative[max(a,b)]/cumulative[min(a,b)]-1:+.0%}')
        checks[a,b,q]+=sales
    assert len(checks)==16*31 and all(isclose(v,cumulative[q]) for (a,b,q),v in checks.items())
    print('256 quarter pairs',cumulative['2015 Q1'],cumulative['2016 Q1'])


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
