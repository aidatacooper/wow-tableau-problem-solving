"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict, Counter
from hashlib import sha256
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import zipfile
from tableauhyperapi import HyperProcess, Connection, Telemetry
from cwtwb.validator import load_workbook_root, validate_against_schema

ROOT = Path(__file__).resolve().parent
BOOK = ROOT / 'outputs/replicated-workbook.twbx'


def close(actual, expected, tol=1e-6):
    assert isclose(float(actual), float(expected), abs_tol=tol, rel_tol=1e-9), (actual, expected)


def read(db, q):
    t = next(t for t in db.catalog.get_table_names('Extract')
             if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(q.replace('@', str(t)))


W,H,DASH = 1200,800,'New product sales'
INPUT=0
REQUIRED_PARAMS=["Sales month"]

def audit(src,dst,xml,params,hp,paths):
    data=src('select year_placeholder from @'.replace('year_placeholder','"Order Date","Segment","Category","Sub-Category","Product Name","Sales"'))
    history=defaultdict(set)
    for d,s,c,b,p,v in data:history[d.month,c,b,p].add(d.year)
    a=Counter()
    for d,s,c,b,p,v in data:
        if d.year-1 not in history[d.month,c,b,p]:a[d.month,d.year,s,c]+=float(v)
    rows=dst('select * from @')
    assert len(rows)==len(a)
    for m,y,s,c,v in rows:close(a[int(m[:2]),int(y),s,c],v)
    return dict(groups=len(a),september={str(y):round(sum(v for (m,t,s,c),v in a.items() if m==9 and t==y),2) for y in range(2020,2024)})


def verify():
    if not __debug__:
        raise RuntimeError('Assertions are required')
    meta = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())
    paths = []
    for row in meta['extracted_data']:
        f = ROOT / row['file']
        assert sha256(f.read_bytes()).hexdigest() == row['sha256']
        paths.append(f)
    assert sha256(BOOK.read_bytes()).hexdigest() != meta['source_workbook']['sha256']
    xml = load_workbook_root(BOOK)
    result = validate_against_schema(xml)
    assert result.schema_available and not result.errors, result.errors
    dash, = xml.findall('./dashboards/dashboard')
    assert dash.get('name') == DASH
    sz = dash.find('size')
    assert int(sz.get('maxwidth')) == W and int(sz.get('maxheight')) == H, sz.attrib
    sheets = {node.get('name') for node in xml.findall('./worksheets/worksheet')}
    assert sheets and all(dash.find(f".//zone[@name='{s}']") is not None for s in sheets)
    params = {c.get('caption') or c.get('name'):c for c in xml.findall("./datasources/datasource[@name='Parameters']/column")}
    assert set(params) == set(REQUIRED_PARAMS), (set(params), REQUIRED_PARAMS)
    assert len(dash.findall(".//zone[@type-v2='paramctrl']")) == len([k for k in params if not k.startswith('Hover ')])
    with TemporaryDirectory() as temp, zipfile.ZipFile(BOOK) as z, HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp:
        assert z.testzip() is None
        assert len([m for m in z.namelist() if m.endswith('.twb')]) == 1
        assert not any(m.lower().endswith(('.png','.jpg','.svg','.twbx')) for m in z.namelist())
        model, = [m for m in z.namelist() if m.endswith('.hyper')]
        target = Path(temp) / 'result.hyper'
        target.write_bytes(z.read(model))
        with Connection(hp.endpoint,str(paths[INPUT])) as origin, Connection(hp.endpoint,str(target)) as result_db:
            def src(q): return read(origin,q)
            def dst(q): return read(result_db,q)
            numbers = audit(src,dst,xml,params,hp,paths)
    summary = dict(acceptance=["native-model","package"],dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
