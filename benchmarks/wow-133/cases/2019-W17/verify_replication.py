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
    by_month = {};monthly={};months={}
    for scope in ['Overall','Furniture','Office Supplies','Technology']:
        test="" if scope=='Overall' else f""" AND "Category"='{scope}' """
        for d,num,den in query(raw, '''DATE_TRUNC('month',"Order Date"),
                SUM(CASE WHEN "Segment"='Consumer' '''+test+''' THEN "Sales" ELSE 0 END),SUM("Sales")''','GROUP BY 1'):
            k=d.year*12+d.month
            by_month[scope,k]=num/den
            monthly[scope,k]=num
            months[k]=den
    rows=query(built,'"Closing","Group","Month","Measure","Change","Published","Calculated","Original"')
    assert len(rows)==12*sum(min(12,n) for n in range(1,48))
    assert root.find(".//zone[@mode='slider']") is not None
    check=set()
    for end,g,m,tag,result,reference,d1,d2 in rows:
        k=int(m[:4])*12+int(m[-2:]);finish=end.year*12+end.month
        assert 0<=finish-k<12 and end.day==1 and finish<max(months)
        t=12 if 'YoY' in tag else 1 if 'MoM' in tag else 0
        v=by_month[g,k]
        if not t:
            same(result,v);same(reference,v)
            assert d1==d2==f'{v:.0%}'
        elif (g,k-t) in by_month:
            same(result,10000*(v-by_month[g,k-t]))
            total=sum(z for (group,month),z in monthly.items() if group==g and month<=finish)
            same(reference,10000*(monthly[g,k]-monthly[g,k-t])/total)
            assert d1==f'{round(result):,}' and d2==f'{round(reference):,}'
        else:assert result is reference is None and d1==d2=='—'
        check.add((finish,k,g,t))
    assert len(check)==len(rows)
    print('两种基点口径共核对',2*len(rows),'格，47 个完整月截止点。')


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
