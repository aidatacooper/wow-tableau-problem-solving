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


W,H,DASH=1100,800,'sales signals'
INPUT=0
REQUIRED_PARAMS=["SELECT A TEST","SELECT A MIDDLE LINE","FILTER TO A SUB-CATEGORY","Hover month","Trend definition"]
ACTION_ONLY=["Hover month","Trend definition"]

def audit(src,dst,xml,params,hp,paths):
    from collections import defaultdict
    import statistics as st
    orig=defaultdict(lambda:defaultdict(float))
    for c,d,v in src('select "Sub-Category","Order Date","Sales" from @'):
        if str(d)[:4] in ('2016','2017','2018'):
            orig[c][str(d)[:7]]+=float(v)
            orig['(All)'][str(d)[:7]]+=float(v)
    rows=dst('select * from @ order by 1,2,3')
    assert len(rows)==sum(2*len(months) for months in orig.values())
    assert len(orig)==18 and len(orig['Furnishings'])==36
    seen=set()
    for c,mid,m,short,long,i,sales,central,lower,upper,dot,*neighbors in rows:
        assert (c,mid,m) not in seen and mid in ('MEAN','MEDIAN')
        seen.add((c,mid,m))
        data=orig[c]
        vals=list(data.values())
        avg=(sum(vals)/len(vals) if mid=='MEAN' else st.median(vals))
        sd=(sum((v-sum(vals)/len(vals))**2 for v in vals)/(len(vals)-1))**.5
        for x,y in [(sales,data[m]),(central,avg),(lower,avg-sd*3),(upper,avg+sd*3)]:assert abs(x-y)<1e-5
        assert i==int(m[-2:])+(int(m[:4])-2016)*12 and dot==1
        seq=sorted(data)
        for idx,val in zip([-3,-2,-1,1,2],neighbors):
            j=seq.index(m)+idx
            if 0<=j<len(seq):assert abs(val-data[seq[j]])<1e-5
            else:assert val is None
    assert len(xml.findall('./worksheets/worksheet'))==3
    assert not xml.findall('./dashboards/dashboard//zone[@is-floating="true"]')
    return dict(categories=len(orig)-1,months=len(orig['(All)']),groups=len(seen))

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
