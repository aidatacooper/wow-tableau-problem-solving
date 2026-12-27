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


W,H,DASH=750,900,'kpis'
INPUT=0
REQUIRED_PARAMS=["Select a KPI to Show"]

def audit(src,dst,xml,params,hp,paths):
    from openpyxl import load_workbook
    from collections import Counter
    f=load_workbook(paths[1],read_only=True,data_only=True)
    it=f['Orders'].values
    header=next(it)
    raw=[]
    for row in it:
        a=list(row)
        for i in (2,3):a[i]=a[i].date().isoformat()
        if a[11] is not None:a[11]=str(a[11])
        raw.append(tuple(a))
    f.close()
    rows=dst('select * from @')
    assert len(rows)==len(raw)==10194
    assert Counter(tuple(str(v) if j in (2,3) else v for j,v in enumerate(row)) for row in rows)==Counter(raw)
    assert len({r[1] for r in raw})==5111
    months={r[2][:7] for r in raw}
    assert len(months)==48 and max(months)=='2026-12'
    assert len({r[15] for r in raw})==17
    dec=[r for r in raw if r[2][:7]=='2026-12']
    s=sum(r[17] for r in dec);pr=sum(r[20] for r in dec)
    close(s,85175.0328);close(pr,8655.8269)
    close(sum(r[17] for r in dec if r[15]=='Chairs'),14966.458)
    assert len(dec)==482 and round(100*pr/s,1)==10.2
    size=xml.find('dashboards/dashboard/size')
    assert [int(size.get(k)) for k in ('minwidth','minheight','maxwidth','maxheight')]==[650,800,750,900]
    assert len(xml.findall("dashboards/dashboard//zone[@type-v2='filter']"))==3
    assert len(xml.findall('worksheets/worksheet'))==5
    assert xml.find(".//shared-view/filter/groupfilter[@member='202612']") is not None
    assert len(xml.findall(".//worksheet/table/view/computed-sort"))==2
    return dict(rows=len(raw),orders=5111,months=48,regions=4,segments=3,subcategories=17,december_sales=s,december_profit=pr,profit_ratio=pr/s)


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
