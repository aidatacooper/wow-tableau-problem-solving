"""Recalculate the business results independently of the workbook builder."""
from collections import Counter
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


W,H,DASH = 1400,800,'Christmas in the UK charts'
INPUT=0
REQUIRED_PARAMS=["Song 1","Song 2","Song 3"]

def audit(src,dst,xml,params,hp,paths):
    raw=src('select "Date","Rank","Song Title","Christmas","Streams","Singer" from @')
    days=Counter();plays=Counter();first={}
    for d,r,t,h,s,singer in raw:
        t=(t or '[untitled]')+' — '+(singer or '[unknown]')
        if h=='Y':
            days[str(d)]+=1;plays[str(d)]+=s
            first[t,d.year]=min(first.get((t,d.year),999),d.to_date().replace(year=2000).timetuple().tm_yday)
    data=dst('select * from @')
    assert len(raw)==len(data)==24800
    assert Counter((str(d),r,(t or '[untitled]')+' — '+(artist or '[unknown]'),h,s) for d,r,t,h,s,artist in raw)==Counter((k,rank,t,h,streams) for yr,day,height,rank,t,artist,h,streams,n,p,msg,k in data)
    assert len(set(t for t,y in first if t.startswith('Last Christmas — ')))>=3
    print('Distinct Christmas recordings:',len(set(t for t,y in first)))
    for yr,day,height,rank,t,artist,h,streams,n,p,msg,k in data:
        assert height+rank==0 and n==days[k] and p==plays[k]
        if msg and (t,2019) in first and (t,2020) in first:
            d=first[t,2019]-first[t,2020]
            assert msg==('Same day' if d==0 else str(abs(d))+' days '+('earlier' if d>0 else 'later'))
        elif h=='Y':assert msg in ['New in 2020','2019 only']
    assert xml.find('.//edit-group-action') is not None
    assert len(xml.findall('./worksheets/worksheet'))==3
    assert all(len(p.findall('.//member'))==len(set(t for t,y in first)) for p in params.values())
    return dict(entries=len(data),festive=sum(days.values()),maximum=max(days.values()),days=len({str(x[0]) for x in raw}))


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
    assert len(dash.findall(".//zone[@type-v2='paramctrl']")) == len([k for k in params if not k.startswith('Hover ')])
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
