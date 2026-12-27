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


W,H,DASH=1100,900,'discovery'
INPUT=0
REQUIRED_PARAMS=["SLICE BY...","SEPARATE SEGMENTS?","SEPARATE YEARS?","REFERENCE LINE?"]

def audit(src,dst,xml,params,hp,paths):
    import csv
    from collections import defaultdict,Counter
    rows=list(csv.DictReader(paths[1].open(encoding='utf-8-sig',newline='')))
    cols=['Product Name','Customer Name','City','Sub-Category','Segment','Quantity','Ship Mode','Category','State','Region']
    key=lambda row:tuple(row[k] for k in cols)+(row['Order Date'].split('/')[-1],)
    g=defaultdict(list);h=defaultdict(list)
    def dollars(x):return int(x.replace('(','-').replace(')','').replace('$','').replace(',',''))
    for row in rows:g[key(row)].append((row['Manufacturer'],dollars(row['Sales']),dollars(row['Profit'])))
    names=', '.join('"'+n+'"' for n in cols)
    for r in src('select '+names+',"Order Date","Sales","Profit" from @'):
        h[tuple(str(q) for q in r[:-3])+(str(r[-3].year+1),)].append(tuple(r[-2:]))
    assert g.keys()==h.keys()
    checks=Counter();maxdiff=0
    for key,group in g.items():
        assert len(group)==len(h[key])
        assert len({r[0] for r in group})==1
        for (maker,whole,net),(s,p) in zip(sorted(group),sorted(h[key])):
            maxdiff=max(maxdiff,abs(s-whole),abs(p-net))
            checks[maker,*key[:5],*key[7:],s,p]+=1
    assert maxdiff<.500001
    detail=dst('select * from @')
    assert Counter(map(tuple,detail))==checks
    assert len(detail)==9994 and len(xml.findall('worksheets/worksheet'))==4
    assert len(xml.findall('.//action/command[@command="tsc:tsl-filter"]'))==1
    groups={}
    for field in ('Maker','Product','Subcategory','Customer','State','City','Family','Region'):
        for annual in (False,True):
            q=dst(f'SELECT sum("Sales"),sum("Profit") FROM @ GROUP BY "{field}","Segment"'+(',"Year key"' if annual else ''))
            groups[field+('Year' if annual else '')]=[len(q),round(min(x for x,y in q)),round(max(x for x,y in q)),round(min(y for x,y in q)),round(max(y for x,y in q))]
    assert groups['Maker']==[525,3,149518,-9240,19008]
    assert groups['Product'][0]==4254
    assert groups['CustomerYear']==[2499,1,23661,-6696,8765]
    assert len(xml.findall('.//reference-line'))==2
    assert {e.get('label-type') for e in xml.findall('.//reference-line')}=={'value'}
    assert {e.get('formula') for e in xml.findall('.//reference-line')}=={'average'}
    assert {e.get('scope') for e in xml.findall('.//reference-line')}=={'per-pane'}
    assert not any(z.get('is-floating')=='true' for z in xml.findall('dashboards/dashboard//zone'))
    assert {k:v.get("value").strip('"')for k,v in params.items()}==dict(zip(REQUIRED_PARAMS,['CUSTOMER','YES','YES','AVERAGE']))

    return dict(matched=len(detail),largest_rounding_difference=round(maxdiff,6),sales=round(sum(r[-2] for r in detail),4),profit=round(sum(r[-1] for r in detail),4),groups=groups)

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
    summary = dict(dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
