"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict, Counter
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


W, H, DASH = 1000, 800, 'Orders analysis'
INPUT = 0
REQUIRED_PARAMS = ['Select a Region','Frequency']

def audit(src,dst,xml,params,hp,paths):
    data=src('select "Customer Name","Region","Order ID","Product Name" from @')
    groups={'All'} | {r[1] for r in data}
    assert groups=={'Central','East','South','West','All'}
    observed=dst('select * from @')
    leaders={}
    for region in sorted(groups):
        customers,products=defaultdict(set),defaultdict(set)
        for person,reg,k,p in data:
            if region in ('All',reg):
                customers[person].add(k)
                products[p].add(k)
        hist=Counter(map(len,customers.values()))
        leaders[region]=sum(len(orders)>=10 for orders in customers.values())
        rows=[r for r in observed if r[0]==region]
        assert {int(r[2]):r[3] for r in rows if r[1]=='Customers'}==hist
        assert all((r[4]=='10+')==(int(r[2])>=10) for r in rows if r[1]=='Customers')
        assert all(str(leaders[region])+' customers' in r[9] for r in rows)
        assert len({r[10] for r in rows})==1
        expected=sorted(((p,len(v)) for p,v in products.items()),key=lambda t:(-t[1],t[0]))[:10]
        got=[(r[8],r[7]) for r in sorted((v for v in rows if v[1]=='Products'),key=lambda v:v[6])]
        assert got==expected,(region,expected,got)
        for n in hist:
            counts=defaultdict(set)
            for person,reg,oid,product in data:
                if region in ('All',reg) and len(customers[person])==n:counts[product].add(oid)
            want=sorted(((product,len(ids)) for product,ids in counts.items()),key=lambda t:(-t[1],t[0]))[:10]
            actual=[(r[8],r[7]) for r in sorted((r for r in rows if r[1]==f'{n:02}'),key=lambda t:t[6])]
            assert actual==want,(region,n)
        if region=='Central':
            assert got[0][0].startswith('Fiskars') and got[0][1]==11
    assert leaders['Central']==40 and len(xml.findall('worksheets/worksheet'))==4
    return dict(input_rows=len(data),ten_plus=leaders,ranked_products=sum(r[1]!='Customers' for r in observed))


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
