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


def read(db, q):
    t = next(t for t in db.catalog.get_table_names('Extract')
             if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(q.replace('@', str(t)))


W,H,DASH = 600,500,'Name trends'
INPUT=0
REQUIRED_PARAMS=["Search"]

def audit(src,dst,xml,params,hp,paths):
    orig=src('select "sex",sum("n"),count(*),count(distinct "name") from @ where "year" between 1950 and 2015 group by 1')
    for sex,total,n,distinct in orig:
        b=dst(f"""select sum("Babies"),count(nullif("Babies",0)),count(distinct "Given name") from @ where "Gender"='{sex}'""")[0]
        assert list(map(int,b))==[int(total),int(n),int(distinct)]
    assert list(dst('select min("Birth year"),max("Birth year") from @')[0])==[1950,2015]
    peaks={}
    for name in ['Jose','Jessie','Angel','Mai','Rody','Zzz']:
        observed=src(f"""select "sex","year","n" from @ where "year" between 1950 and 2015 and lower("name")=lower('{name}')""")
        a={(s,int(y)):v for s,y,v in observed}
        series=dst(f"""select "Gender","Birth year","Babies","Peak label" from @ where "Given name"='{name}'""")
        if a:
            yrs=[y for _,y in a]
            assert len(series)==len(set(k for k,y in a))*(max(yrs)-min(yrs)+1)
        assert bool(series)==bool(a)
        for s,y,b,label in series:
            assert b==a.get((s,y),0)
            if label:
                assert (b,y)==max((v,t) for (g,t),v in a.items() if g==s)
                peaks[name+s]=y
    return dict(rows=sum(int(r[2]) for r in orig),peaks=peaks)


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
