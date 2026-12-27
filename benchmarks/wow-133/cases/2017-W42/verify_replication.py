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


def close(actual, expected, tol=1e-6):
    assert isclose(float(actual), float(expected), abs_tol=tol, rel_tol=1e-9), (actual, expected)


def read(db, q):
    t = next(t for t in db.catalog.get_table_names('Extract')
             if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(q.replace('@', str(t)))


W, H, DASH = 800, 600, 'Market basket'
INPUT = 1
REQUIRED_PARAMS = ['Top N']

def audit(src,dst,xml,params,hp,paths):
    orders = defaultdict(list)
    for k,cat,v in src('select "Order ID","Product Sub-Category","Sales" from @'):
        orders[k].append((cat, round(v,4)))
    combinations = Counter()
    totals, baskets, freq = defaultdict(float), defaultdict(set), Counter()
    for order, lines in orders.items():
        for j,(cat,v) in enumerate(lines):
            for other,x in lines[:j]:
                if cat == other:
                    continue
                a,b = sorted(((cat,v),(other,x)))
                pair = (a[0],b[0])
                combinations[(b[0],a[0],b[1],a[1])] += 1
                totals[pair] += v+x
                baskets[pair].add(order)
                freq[pair] += 1
    with Connection(hp.endpoint,str(paths[0])) as ref:
        other = Counter((a,b,round(x,4),round(y,4)) for a,b,x,y in
                        read(ref,'select "Product Sub-Category","Product Sub-Category1","Sales","Sales1" from @'))
    assert combinations == other and sum(combinations.values()) == 3514
    import csv,openpyxl
    original={row:(int(order),cat,round(sales,4)) for row,order,cat,sales in src('select "Row ID","Order ID","Product Sub-Category","Sales" from @')}
    xl={row:(order,cat,round(val,4)) for row,order,cat,val in list(openpyxl.load_workbook(paths[2],read_only=True)['Orders'].values)[1:]}
    assert len(xl)==8399 and xl==original
    pairs=dst('select * from @')
    with paths[3].open(encoding='utf-8-sig') as f:
        csvdata=[(int(a),int(b),int(o),x,y,float(v),float(w)) for a,b,o,x,y,v,w in list(csv.reader(f))[1:]]
    assert Counter(tuple(q) for q in pairs)==Counter(csvdata)
    assert len(pairs)==len({tuple(q[:2]) for q in pairs})==3514
    actual=defaultdict(float)
    for a,b,o,x,y,v,w in pairs:
        assert x<y and original[a]==(o,x,round(v,4)) and original[b]==(o,y,round(w,4))
        actual[x,y]+=v+w
    assert set(totals)==set(actual)
    for key in totals:close(actual[key],totals[key])
    order=sorted(totals,key=lambda k:(-round(totals[k],4),k))
    assert order[0]==('Office Machines','Paper')
    close(actual[order[0]],428708.38)
    assert params['Top N'].get('value')=='20'
    top=xml.find(".//worksheet//groupfilter[@function='end']")
    assert top.get('count')=='[Parameters].'+params['Top N'].get('name')
    assert top.find('groupfilter').get('direction')=='DESC'
    return dict(orders=len(orders),combos=len(order),first=' & '.join(order[0]),sales=round(totals[order[0]],2),line_pairs=len(pairs))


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
