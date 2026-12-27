"""Recalculate the business results independently of the workbook builder."""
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


W,H,DASH = 800,700,'Home price changes'
INPUT=0
REQUIRED_PARAMS=['WHEN DID YOU PURCHASE?','WHERE DID YOU BUY?']

def audit(src,dst,xml,params,hp,paths):
    original={(str(m),s):x for m,s,x in src('select "Month","Pivot Field Names","Pivot Field Values" from @')}
    rows=dst('select * from @')
    markets={s for m,s in original}
    months=sorted({m for m,s in original})
    assert len(original)==len(rows)==len(markets)*len(months)==26520
    assert len(params['WHEN DID YOU PURCHASE?'].findall('.//member'))==len(months)
    assert len(params['WHERE DID YOU BUY?'].findall('.//member'))==len(markets)-1
    latest=months[-1]
    for dt,label,state,index,final in rows:
        assert label==dt.to_date().strftime('%B %Y') and final==int(str(dt)==latest)
        close(index,original[str(dt),state])
        assert index>0
    # Re-evaluate the fixed-level calculation inside the packaged data engine.
    endpoints=dst('''WITH last AS (SELECT "Market" AS k,"Index level" AS v FROM @ WHERE "Last month"=1)
              SELECT "Month","Market",v/"Index level"-1 FROM @ JOIN last ON k="Market"''')
    assert len(endpoints)==len(rows)
    focus={}
    for m,s,delta in endpoints:
        close(delta,(original[latest,s]-original[str(m),s])/original[str(m),s])
        if str(m)=='2009-01-01' and s in ('US','CA'):
            focus[s]=round(delta*100,1)
    assert focus=={'CA':60.2,'US':29.4}
    assert xml.findall('.//reference-line')
    assert {x.get('class') for x in xml.findall('.//panes/pane/mark')} >= {'Circle','Line'}
    return dict(market_months=len(rows),months=len(months),markets=len(markets),percent=focus)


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
    assert len(dash.findall(".//zone[@type-v2='paramctrl']")) == len(params)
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
