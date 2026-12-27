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


W,H,DASH=1250,750,'Executive sales'
INPUT=0
REQUIRED_PARAMS=[]

def audit(src,dst,xml,params,hp,paths):
    orders=defaultdict(lambda:[0.0,0.0,0,0.0])
    for cat,sub,region,seg,day,s,p,q,d in src('select "Category","Sub-Category","Region","Segment","Order Date","Sales","Profit","Quantity","Discount" from @'):
        a=orders[cat,sub,region,seg,str(day.year),day.month]
        for j,v in enumerate((s,p,q,d)):a[j]+=v
    all_rows=dst('''select "Category","Sub-Category","Region","Segment","Year","Month","Period",
             "Sales units"/10000.0,"Profit units"/10000.0,"Quantity","Discount units"/100.0,"Window" from @''')
    assert len(all_rows)==len(orders)
    for r in all_rows:
        for v,truth in zip(r[7:11],orders[tuple(r[:6])]):close(v,truth)
        assert (r[-1]=='Current')==(r[4]=='2017')
    kpis=[round(sum(r[j] for r in all_rows if r[-1]=='Current')) for j in range(7,11)]
    assert kpis==[733215,93439,12476,518]
    month_col=next(v for v in xml.findall('.//datasource/column') if v.get('caption')=='Calendar month')
    assert month_col.get('role')=='dimension' and month_col.get('datatype')=='date'
    for sheet in ['Sales','Profit']:
        cols=xml.find(".//worksheet[@name='"+sheet+"']/table/cols")
        assert month_col.get('name').strip('[]') in cols.text
        assert len({(r[4],r[5]) for r in all_rows})==48
    panels=xml.findall(".//dashboards/dashboard/zones//zone")
    assert len([t for t in panels if t.get('type-v2')=='layout-flow'])==5
    assert not any(t.get('type-v2')=='layout-basic' or t.get('is-floating')=='true' for t in panels)
    controls=[t for t in panels if t.get('type-v2')=='filter']
    assert len(controls)==4 and all(t.get('param','').startswith('[') for t in controls)
    assert len(xml.findall('./shared-views/shared-view/filter'))==4
    assert len(xml.findall('worksheets/worksheet'))==3
    def style(t):return {z.get('attr'):z.get('value') for z in t.findall('zone-style/format')}
    assert all(style(t)['margin']=='5' for t in controls)
    group=next(z for z in panels if style(z).get('background-color','').upper()=='#F5F5F5')
    cards=group.findall('zone')
    assert len(cards)==3
    assert all(style(n)['margin-left']==style(n)['margin-right']=='20' for n in cards)
    assert all(int(style(x)['margin-bottom'])+int(style(y)['margin-top'])==20 for x,y in zip(cards,cards[1:]))
    assert all(style(n)['border-style']=='solid' for n in cards)
    return dict(flow_containers=5,shared_filters=4,monthly_slices=len(all_rows),latest_kpis=kpis)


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
