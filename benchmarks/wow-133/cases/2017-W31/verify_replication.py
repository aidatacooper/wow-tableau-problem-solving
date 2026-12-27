"""Recalculate the business results independently of the workbook builder."""
from collections import Counter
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


def read(db, q):
    t = next(t for t in db.catalog.get_table_names('Extract')
             if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(q.replace('@', str(t)))


W,H,DASH = 800,500,'Monthly births'
INPUT=0
REQUIRED_PARAMS=["County","State","Highlight year"]

def audit(src,dst,xml,params,hp,paths):
    a=Counter()
    for k,y,m,b in src('select "County","Year","Month Code","Births" from @'):a[k,str(y),m]+=b
    rows=dst('select "District","Vintage","Month number",min("Births"),max("Births"),count(*) from @ group by 1,2,3')
    assert len(a)==len(rows)
    for k,y,m,lo,hi,n in rows:assert n==2 and a[k,y,m]==lo==hi
    for st in {r[0][-2:] for r in rows}:
        opts={m.get('value').strip(chr(34)) for m in params['County '+st].findall('.//member')}
        assert opts=={'All counties'}|{k[:-4] for k,*_ in rows if k[-2:]==st},(st,opts)
    return dict(counties=len(set(x[0] for x in a)),months=len(a),births=sum(a.values()),montgomery2015=sum(a['Montgomery County, PA','2015',m] for m in range(1,13)))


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
    states={m.get('value').strip(chr(34)) for m in params['State'].findall('.//member')}
    assert len(states)>40 and set(params)=={'State','Highlight year'}|{'County '+x for x in states}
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
