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


W,H,DASH=600,1000,'city profit'
INPUT=0
REQUIRED_PARAMS=["Sort by"]

def audit(src,dst,xml,params,hp,paths):
    a=dict(src('select "State",sum("Profit") from @ group by 1'));b=dst('select "State",sum("Profit") from @ group by 1')
    for k,v in b:close(v,a[k])
    x=src('select "State","City","Sub-Category",sum("Profit") from @ group by 1,2,3')
    y=dst('select "State","City","Sub-Category Profit","Profit" from @')
    assert len(x)==len(y)
    for u,v in zip(sorted(x),sorted(y)):
        assert u[:3]==v[:3]
        close(u[3],v[3])
    z=dst('select "Place",min("Overall"),sum("Profit"),min("Position"),min("Sign") from @ group by 1 order by 3 desc')
    for i,(k,v,p,j,s) in enumerate(sorted(z)):
        close(v,p)
        assert i==j and s==('Gain' if p>=0 else 'Loss')
    assert len(xml.findall('./worksheets/worksheet'))==5
    assert any('City:' in x.get('column','') for x in xml.find("./worksheets/worksheet[@name='Map']").findall('.//encodings/lod'))
    for n in ['CityState Tooltip','Line','Sub-Category Profit']: assert n in str([x.text for x in xml.iter('run')])
    assert xml.find(".//mark[@class='Multipolygon']") is not None and xml.find(".//mark[@class='Circle']") is not None
    assert xml.find(".//encoding[@type='centersize']") is not None
    assert set(map(tuple,src('select distinct "State","City" from @')))==set(map(tuple,dst('select distinct "State","City" from @')))
    assert z[0][0]=='New York City, NY' and round(z[0][1])==62037
    return dict(cities=len(z),states=len(a),categories=len(x),first=z[0][0],last=z[-1][0])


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
    dash,*others = xml.findall('./dashboards/dashboard')
    assert [x.get('name') for x in others]==globals().get('MORE',[])
    assert dash.get('name') == DASH
    sz = dash.find('size')
    if globals().get("AUTO",False):assert sz.get("sizing-mode")=="automatic"
    else:assert int(sz.get('maxwidth')) == W and int(sz.get('maxheight')) == H, sz.attrib
    sheets = {node.get('name') for node in xml.findall('./worksheets/worksheet')}
    assert sheets and all(dash.find(f".//zone[@name='{s}']") is not None or any(s in (r.text or '') for r in xml.iter('run')) for s in sheets)
    params = {c.get('caption') or c.get('name'):c for c in xml.findall("./datasources/datasource[@name='Parameters']/column")}
    assert set(params) == set(REQUIRED_PARAMS), (set(params), REQUIRED_PARAMS)
    assert len(xml.findall("./dashboards/dashboard//zone[@type-v2='paramctrl']")) == len([k for k in params if k not in globals().get('ACTION_ONLY',[]) and not k.startswith('Hover ')])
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
    summary = dict(dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
