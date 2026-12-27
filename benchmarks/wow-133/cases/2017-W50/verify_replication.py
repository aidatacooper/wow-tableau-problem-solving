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


def read(db, q):
    t = next(t for t in db.catalog.get_table_names('Extract')
             if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(q.replace('@', str(t)))


W,H,DASH = 800,600,'UK box office'
INPUT=0
REQUIRED_PARAMS=['Week ending']

def audit(src,dst,xml,params,hp,paths):
    rows=src('select "Film","Date","Weekend Gross","Total Gross to date" from @')
    days=sorted({d for f,d,w,g in rows})
    out=dst('select * from @')
    # Every film needs a separate mark per observed week, even on a continuous aggregate axis.
    chart=xml.find(".//worksheets/worksheet[@name='Cumulative gross']")
    path=chart.find(".//encodings/path")
    order=next(v for v in xml.findall(".//datasource/column") if v.get("caption")=="Week order")
    assert path is not None and order.get('name').strip('[]') in path.get('column','')
    assert order.get('role')=='dimension'
    formulas=str([x.get('formula') for x in xml.iter('calculation')])
    assert 'FIXED' in formulas and 'MAX' in formulas and len(xml.findall('.//groupfilter[@count="10"]'))>=1
    assert len(out)==len({(d,f) for f,d,w,g in rows})
    totals=defaultdict(lambda:[0,0])
    for f,d,w,g in rows:
        totals[f,d][0]+=w;totals[f,d][1]+=g
    for day,f,j,d,g,w in out:
        assert day==str(d) and [w,g]==totals[f,d]
        assert j==sorted(t for film,t in totals if film==f).index(d)+1
    for day in days:
        current={f for f,d,w,g in rows if d==day and w>0}
        gross=defaultdict(int)
        film_days=defaultdict(set)
        total=defaultdict(int)
        for f,d,w,g in rows:
            if f in current and d<=day:
                gross[f]+=w
                total[f,d]+=g
                film_days[f].add(d)
        chosen=sorted(current,key=lambda f:(-gross[f],f))[:10]
        winner=max(chosen,key=lambda f:total[f,day])
        active={r[1] for r in out if r[3]==day and r[5]>0}
        ranked=sorted(active,key=lambda film:(-sum(r[5] for r in out if r[1]==film and r[3]<=day),film))[:10]
        assert chosen==ranked and winner==max(ranked,key=lambda film:totals[film,day][1])
    assert winner=='Thor: Ragnarok' and total[winner,days[-1]]==29306199
    assert 'Frozen' not in chosen and len(days)==13
    return dict(weekends=len(days),latest=str(days[-1]),leader=winner,gross=total[winner,days[-1]],marks=len(out))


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
