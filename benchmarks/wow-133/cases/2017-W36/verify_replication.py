"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict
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


W,H,DASH=800,600,'Airport skyline'
INPUT=0
REQUIRED_PARAMS=['Select your area','Drive limit']

def audit(src,dst,xml,params,hp,paths):
    raw=defaultdict(list)
    for region,airport,mins,n in src('select "LAD16NM","AirportName","Avg_RepTime","Avg_AggregatedWeeklyDirectDestinations2013" from @'):
        raw[region,airport].append((mins,n))
    expected=defaultdict(dict)
    for (area,airport),values in raw.items():
        count=sum(r[1] for r in values if r[1] is not None)
        if count>=100:
            drive=[r[0] for r in values if r[0] is not None]
            expected[area][airport]=(sum(drive)/len(drive),count)
    model=defaultdict(dict)
    for area,airport,corner,drive,n,x,y,title,nearest in dst('select * from @'):
        m,k=expected[area][airport]
        close(drive,m)
        assert n==k and area in title and nearest in title
        assert nearest==min(expected[area],key=lambda a:(expected[area][a][0],a))
        model[area,airport][corner]=(x,y)
    assert len(model)==sum(map(len,expected.values()))
    for key,points in model.items():
        m,n=expected[key[0]][key[1]]
        assert sorted(points)==list('0123')
        assert [points[k][1] for k in '0123']==[0,n,n,0]
        close(points['2'][0]-points['1'][0],m)
        close(points['3'][0]-points['0'][0],m)
    for area,trips in expected.items():
        spans=sorted((model[area,k]['0'][0],model[area,k]['3'][0],trips[k][0]) for k in trips)
        assert all(a[1]<b[0] and a[2]<=b[2]+1e-6 for a,b in zip(spans,spans[1:]))
    base=expected['North Hertfordshire']
    assert len(base)==20 and {a for a,(m,k) in base.items() if m<=60}=={'Luton','Stansted'}
    assert base['Luton'][1]==264 and len(expected)==346
    return dict(areas=len(expected),polygons=len(model),within_60=2,closest='Luton',minutes=round(base['Luton'][0],2))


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
