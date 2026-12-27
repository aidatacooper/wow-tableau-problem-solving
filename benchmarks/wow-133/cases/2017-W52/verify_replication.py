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


W,H,DASH=800,600,'christmas'
INPUT=0
REQUIRED_PARAMS=[]
MORE=['Published size']

def audit(src,dst,xml,params,hp,paths):
    import base64,csv
    csv.field_size_limit(5000000)
    with paths[1].open(encoding='utf8') as f:catalog=list(csv.DictReader(f))
    assert len(catalog)==4
    for dash in xml.findall('dashboards/dashboard'):
        assert [q.get('name') for q in dash.findall('.//zone[@type-v2="NONE"]')]==['Chocolate favourites']
        assert len(dash.findall('.//zone[@type-v2="bitmap"]'))==4
        with zipfile.ZipFile(BOOK) as z:
            for zone,photo in zip(dash.findall('.//zone[@type-v2="bitmap"]'),catalog):
                data=base64.b64decode(photo['photo_base64'],validate=True)
                assert sha256(data).hexdigest()==photo['sha256'] and z.read(zone.get('param'))==data
    a=src('select * from @');b=dst('select * from @')
    assert len(a)==len(b)==38
    winners={}
    for brand,c,k,v,s,order in b:
        t=sorted([(p,n) for p,g,n in a if g==brand],key=lambda x:(-x[0],x[1]))
        assert t[int(k)-1]==(v,c) and catalog[int(order)-1]['brand']==brand
        assert s==('Favourite' if int(k)==1 else 'Last' if int(k)==len(t) else 'Other')
        if s=='Favourite':winners[brand]=[c,v]
    assert len(winners)==4
    return winners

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
        assert len([n for n in z.namelist() if n.startswith('Image/')])==4 and not any(n.lower().endswith('.twbx') for n in z.namelist())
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
