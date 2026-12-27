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


W,H,DASH = 500,620,'Disney domination'
INPUT=1
REQUIRED_PARAMS=[]

def audit(src,dst,xml,params,hp,paths):
    from collections import Counter
    rows=src('select "Distributor","Gross" from @ where "Year"=2016')
    stats=Counter()
    for d,g in rows:stats[d]+=int(g)
    top=[n for n,g in stats.most_common(4)]
    assert top==['Buena Vista','Warner Bros.','20th Century Fox','Universal'] and len(stats)==7
    with Connection(hp.endpoint,str(paths[0])) as origin:
        grid=read(origin,'select "Column","Row","Percentage" from @')
    layout=dst('select "Column","Row","Cut","Link","Cell" from @')
    assert len(layout)==100 and set(map(tuple,grid))=={(x,y,q) for x,y,q,l,c in layout}
    assert all(abs(10*(y-1)+x-q*100)<1e-8 and l=='2016' and c==str(x)+'-'+str(y) for x,y,q,l,c in layout)
    with TemporaryDirectory() as tmp,zipfile.ZipFile(BOOK) as z:
        f=Path(tmp)/'movie.hyper'
        f.write_bytes(z.read(next(x for x in z.namelist() if x.endswith('tickets.hyper'))))
        with Connection(hp.endpoint,str(f)) as db:
            imported=read(db,'select * from @')
        assert Counter(rows0 for rows0 in map(tuple,imported))==Counter(('2016',k,g,*[g if k==name else 0 for name in top]) for k,g in rows)
    sheets=xml.findall('./worksheets/worksheet')
    assert len(sheets)==4
    for w in sheets:
        assert len(w.findall('table/view/datasources/datasource'))==2
        assert w.find('table/join-lod-include-overrides/column').text.endswith('.[Link]')
    return dict(gross={n:stats[n] for n in top},market=sum(stats.values()),percent=[round(100*stats[n]/sum(stats.values()),1) for n in top],tiles=[int(100*stats[n]/sum(stats.values())) for n in top],rows=len(rows))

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
        assert len([x for x in z.namelist() if x.endswith('.hyper')])==2
        model, = [m for m in z.namelist() if m.endswith('model.hyper')]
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
