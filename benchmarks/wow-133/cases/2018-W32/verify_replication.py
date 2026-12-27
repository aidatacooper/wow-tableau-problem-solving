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


W,H,DASH=800,700,'footprint'
INPUT=0
REQUIRED_PARAMS=["Nation","Basis","Hover year"]

def audit(src,dst,xml,params,hp,paths):
    a={(c,int(y),k):v for c,y,k,v in src('select country,year,record,total from @')}
    assert len(a)==26106
    with Connection(hp.endpoint,str(paths[1])) as db:
        assert a=={(c,int(y),k):v for c,y,k,v in read(db,'select country,year,record,total from @')}
    b=dst('select "Country","Year key","Year number","Type","Capacity","Footprint","Top value","Base value","Balance","Result" from @ where "Trace"=\'Capacity\'');z={}
    assert len(b)==sum(1 for (c,y,k),v in a.items() if k in ('EFProdPerCap','EFConsPerCap') and v is not None and a.get((c,y,'BiocapPerCap')) is not None)
    assert dst('select count(*) from @ where "Trace"=\'Footprint\'')[0][0]==len(b)
    assert dst('select count(*) from @ where "Height" is not null')[0][0]>0
    for c,j,y,t,u,v,h,l,x,r in b:
        close(u,a[c,y,'BiocapPerCap']);close(v,a[c,y,'EFProdPerCap' if t=='Production' else 'EFConsPerCap']);close(x,u-v);close(h-l,abs(x))
        if (c,t) in [('World','Consumption'),('Mexico','Production')] and y==2014:z[c]=round(x,3)
    assert len(z)==2
    return dict(years=len(b)//2,balances=z)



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
