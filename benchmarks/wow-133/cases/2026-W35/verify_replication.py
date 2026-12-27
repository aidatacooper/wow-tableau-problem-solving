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


def read(db, q):
    t = next(t for t in db.catalog.get_table_names('Extract')
             if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(q.replace('@', str(t)))


W,H,DASH=1000,800,'cyclones'
INPUT=0
REQUIRED_PARAMS=["Date convention"]

def audit(src,dst,xml,params,hp,paths):
    import csv
    from datetime import datetime
    from collections import Counter
    # Validate the complete projection in bounded chunks, with no dependence
    # on the input order retained by Hyper.
    sums=Counter()
    with paths[1].open(encoding='utf-8-sig',newline='') as fh:
        it=csv.reader(fh)
        keys=next(it)
        for a in it:
            s=a[5]
            stamp=datetime.strptime(s,'%d/%m/%Y %H:%M' if '/' in s else '%Y-%m-%d %H:%M:%S')
            wind=None if not a[14].strip() else float(a[14])
            d=(int(a[1]),a[4],a[0],s,str(stamp),float(a[7]),float(a[8]),wind,int(a[16]))
            sums[sha256(repr(d).encode()).digest()]+=1
    assert sum(sums.values())==len(sums)==724816
    query='select "Season","Name","SID","Iso Time","Recorded at","LAT","LON","USA Wind","USA SSHS" from @'
    for year in range(1840,2030,10):
        for a in dst(query+f' where "Season" between {year} and {year+9}'):
            a[4]=str(a[4])
            k=sha256(repr(tuple(a)).encode()).digest()
            assert sums.pop(k)==1
    assert not sums
    totals=dst('''select count(*),count(distinct "SID"),count(distinct "Season"),count("USA Wind"),count(distinct "USA SSHS"),min("Recorded at"),max("Recorded at") from @''')[0]
    assert totals[:5]==[724816,13553,179,401635,11],totals
    q='''with storm as (select *,min("Recorded at") over (partition by "Season","Name") d from @)
    select "Name",count(*),max("USA Wind") from storm where "Season"=2026 and date_trunc('month',d)='2026-06-01' group by "Name"'''
    june={n:(c,w) for n,c,w in dst(q)}
    assert len(june)==6 and sum(t[0] for t in june.values())==236 and june['MEKKHALA']==(71,124)
    assert len(xml.findall('worksheets/worksheet'))==2
    assert len(xml.findall('dashboards/dashboard//zone[@type-v2="filter"]'))==2
    assert xml.find('.//shared-view/filter/groupfilter[@member="202606"]') is not None
    assert xml.find('.//shared-view/filter/groupfilter[@member="2026"]') is not None
    assert xml.find('.//action/command[@command="tsc:brush"]') is not None
    return dict(rows=totals[0],ids=totals[1],seasons=totals[2],wind=totals[3],categories=totals[4],start=str(totals[5]),end=str(totals[6]),june=june)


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
        assert target.read_bytes()==paths[0].read_bytes()
        with Connection(hp.endpoint,str(paths[INPUT])) as origin, Connection(hp.endpoint,str(target)) as result_db:
            def src(q): return read(origin,q)
            def dst(q): return read(result_db,q)
            numbers = audit(src,dst,xml,params,hp,paths)
    summary = dict(dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
