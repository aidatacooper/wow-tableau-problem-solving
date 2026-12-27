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


W,H,DASH = 940,780,'City radius'
INPUT=0
REQUIRED_PARAMS=["Center","Miles"]

def audit(src,dst,xml,params,hp,paths):
    from math import radians,sin,cos,asin,sqrt
    raw=src('select "City","State","Latitude","Longitude","Sales" from @ where "City" is not null')
    a={c+' / '+s:(x,y,v) for c,s,y,x,v in raw}
    x,y,_=a['Fayetteville / Arkansas']
    r=dst('select "Location","East","North","Sales" from @ where "Bearing" is null')
    assert dst('select count(distinct "Bearing") from @')[0][0]==180
    assert len(a)==len(r)
    for k,u,v,s in r:assert a[k]==(u,v,s)
    assert any('DISTANCE(' in c.get('formula','') for c in xml.iter('calculation'))
    ranges={}
    for city,miles in [('Fayetteville / Arkansas',113),('Fayetteville / Arkansas',250),('Fayetteville / Arkansas',500),('Seattle / Washington',125)]:
        x0,y0,_=a[city]
        ranges[str(miles)]=sorted(k for k,u,v,s in r if 7917.6*asin(sqrt(sin(radians((y0-v)/2))**2+cos(radians(y0))*cos(radians(v))*sin(radians((x0-u)/2))**2))<=miles)
    (ROOT/'outputs/expected.json').write_text(json.dumps(ranges),encoding='utf8')
    return dict(cities=len(r),nearby=sum(7917.6*asin(sqrt(sin(radians((y-v)/2))**2+cos(radians(y))*cos(radians(v))*sin(radians((x-u)/2))**2))<=250 for k,u,v,s in r))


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
    summary = dict(acceptance=["native-model","package"],dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
