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


W,H,DASH=1200,650,'discount'
INPUT=0
REQUIRED_PARAMS=[]

def audit(src,dst,xml,params,hp,paths):
    import statistics,math
    from collections import defaultdict,Counter
    data=defaultdict(list)
    for c,k,q,v,d in src('select "Product Name","Sub-Category","Quantity","Sales","Discount" from @'):data[c].append((k,q,v,d))
    rows=dst('select * from @')
    assert len(data)==len(rows)==380
    bins=Counter()
    for k,c,q,s,v,t,d,w,count in rows:
        z=data.pop(c)
        assert {x[0] for x in z}=={k} and count==1 and 0<=w<=1
        assert sum(x[1] for x in z)==q and int(s)==q
        close(v,sum(x[2] for x in z)/q);close(d,sum(x[3] for x in z)/len(z))
        assert (t<=d+1e-10 and t+.05>=d-1e-10)
        bins[k,q]+=1
    assert not data
    assert len(xml.findall(".//reference-line[@boxplot-whisker-type='standard']"))==1
    assert len(xml.findall(".//dashboard//zone[@type-v2='NONE']"))==3
    assert not any(v.get('is-floating')=='true' for v in xml.findall('.//dashboard//zone'))
    stats={}
    for k in sorted({r[0] for r in rows}):
        vals=sorted(r[2] for r in rows if r[0]==k)
        cut=(len(vals)+1)//2
        l,m,h=(statistics.median(x) for x in (vals[:cut],vals,vals[-cut:]))
        stay=[v for v in vals if l-1.5*(h-l)<v<h+1.5*(h-l)]
        stats[k]=[min(stay),l,m,h,max(stay)]
    return dict(products=len(rows),units=sum(x[2] for x in rows),groups=len(bins),stats=stats)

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
    assert xml.findall('.//edit-group-action')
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
