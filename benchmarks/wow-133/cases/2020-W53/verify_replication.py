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


W,H,DASH = 1200,800,'Executive sales'
INPUT=0
REQUIRED_PARAMS=[]

def audit(src,dst,xml,params,hp,paths):
    import csv,base64
    row,=list(csv.DictReader(paths[1].open(encoding='utf8')))
    assert row['width']=='120' and row['height']=='40' and sha256(base64.b64decode(row['png'])).hexdigest()==row['sha256']
    a=src('select sum("Sales"),sum("Profit"),sum("Quantity"),avg("Discount") from @')[0]
    b=dst('select sum("Sales"),sum("Profit"),sum("Units"),avg("Discount") from @')[0]
    for x,y in zip(a,b):close(x,y)
    raw=src('''select "Segment",date_trunc('quarter',"Order Date"),sum("Sales") from @ group by 1,2 order by 1,2''')
    grouped=dst('select "Segment","Quarter",sum("Sales") from @ group by 1,2 order by 1,2')
    assert len(raw)==len(grouped)==48
    for (s,t,x),(ss,tt,y) in zip(raw,grouped):
        assert s==ss and str(t)[:10]==str(tt)[:10];close(x,y)
    assert len(xml.findall('./worksheets/worksheet'))==10
    zones=xml.findall('./dashboards/dashboard//zone')
    assert all(z.get('is-floating','false')=='false' for z in zones)
    assert len([z for z in zones if z.get('type-v2')=='bitmap'])==1
    styles=[{a.get('attr'):a.get('value') for a in z.findall('./zone-style/format')} for z in zones]
    assert sum(s.get('margin')=='10' and s.get('padding')=='10' and s.get('border-color')=='#d4d4d4' and s.get('border-width')=='1' for s in styles)==4
    for h,marg in [(2,30),(3,10)]:
        lines=[z for z,s in zip(zones,styles) if z.get('fixed-size')==str(h) and s.get('margin-left')==s.get('margin-right')==str(marg)]
        assert len(lines)==3
    return dict(sales=round(a[0],2),profit=round(a[1],2),units=a[2],discount=round(a[3],4),quarters=len(grouped),cards=4,dividers=6,logo=row['sha256'])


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
        import csv
        with paths[1].open(encoding='utf-8') as stream:
            asset,=csv.DictReader(stream)
        images=[m for m in z.namelist() if m.lower().endswith(('.png','.jpg','.jpeg','.svg','.twbx','.gif','.bmp'))]
        assert len(images)==1 and images[0].lower().endswith('.png') and sha256(z.read(images[0])).hexdigest()==asset['sha256']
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
