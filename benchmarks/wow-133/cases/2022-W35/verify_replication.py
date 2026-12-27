"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict, Counter
from datetime import date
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


W,H,DASH=1000,600,'Three month review'
INPUT=0
REQUIRED_PARAMS=['As of','Metric']

def audit(src,dst,xml,params,hp,paths):
    base=defaultdict(lambda:[0.,0.,0,0])
    for sub,order,ship,s,p in src('select "Sub-Category","Order Date","Ship Date","Sales","Profit" from @'):
        for cat in (sub,'Grand Total'):
            values=base[order.year*12+order.month-1,cat]
            values[0]+=s;values[1]+=p;values[2]+=(ship.to_date()-order.to_date()).days;values[3]+=1
    keys=sorted({k for k,c in base},reverse=True)
    def month(k):return date(k//12,k%12+1,1).strftime('%B %Y')
    periods={month(k):k for k in keys}
    metrics={'Sales':0,'Profit':1,'Avg. Days to Ship':2}
    def get(k,cat,field):
        if (k,cat) not in base:return None
        row=base[k,cat]
        return row[field] if field!=2 else row[2]/row[3]
    observed=dst('select * from @')
    assert len(observed)==len(keys)*len(metrics)*19*5
    assert len({(r[0],r[1],r[2],r[3]) for r in observed})==len(observed)
    assert len(xml.findall('.//worksheets/worksheet'))==1
    assert [m.get('value').strip('"') for m in params['As of'].findall('.//member')]==list(periods)
    counts=Counter()
    for selected,field,row,col,label,cat,title,metric,tip,v,fill,width in observed:
        k=periods[selected];c=int(col);m=metrics[field]
        assert title==['Sub-Category',month(k-2),month(k-1),month(k),'Latest Month Growth'][c]
        if row=='00':
            assert title==label and fill=='Header'
            continue
        if c==0:
            assert cat==label
            continue
        if c==4:
            a,b=get(k-1,cat,m),get(k,cat,m)
            expected=None if a in (None,0) or b is None else (b-a)/abs(a)
            if expected is not None:
                good=b<=a if m==2 else b>=a
                assert fill==('Better' if good else 'Worse')
                assert label[0]==('▲' if b>a else '▼' if b<a else '•')
                counts[fill]+=1
        else:
            expected=get(k-3+c,cat,m)
            if expected is not None:
                assert f'{v:,.2f}'==tip and f'{v:,.0f}'==label
        if expected is None:
            assert v is None and label=='—'
        else:close(v,expected)
    k=keys[0]
    values=[round(get(x,'Grand Total',0)) for x in (k-2,k-1,k)]
    assert values==[77777,118448,83829]
    return dict(states=len(keys)*3,cells=len(observed),growth_colors=dict(counts),latest_sales=values)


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
