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


W,H,DASH=1100,800,'providers'
INPUT=0
REQUIRED_PARAMS=[]

def audit(src,dst,xml,params,hp,paths):
    from collections import Counter
    with Connection(hp.endpoint,str(paths[1])) as other:
        pops=dict(read(other,'select st,"Population" from @'))
    assert len(pops)==55 and len([n for n in pops.values() if n])==51
    assert src('select count(*) from @')==[[2265285]]
    columns='"NPI",lst_nm,frst_nm,gndr,"Grd_yr",pri_spec,cty,st'
    lines=src("select "+columns+" from @ where pri_spec='OBSTETRICS/GYNECOLOGY'")
    assert len(lines)==55949
    detail=Counter(tuple(t)+(pops[t[-1]],) for t in lines)
    assert detail==Counter(tuple(q) for q in dst('select * from @'))
    assert len(detail)==41952
    assert len({a[0] for a in detail})==31075
    assert len({a[0] for a in detail if a[-2]=='TX'})==2325
    assert len(xml.findall('worksheets/worksheet'))==2
    assert {w.get('caption') for w in xml.findall('datasources/datasource/column') if w.get('caption')} >= {'Providers per Capita','Providers'}
    assert xml.find(".//action/command[@command='tsc:tsl-filter']") is not None
    assert len(xml.findall(".//dashboard//zone[@type-v2='filter']"))==4
    table=xml.find(".//worksheet[@name='List of Providers']")
    assert '[none:Grd_yr:ok]' in table.findtext('table/rows'), table.findtext('table/rows')
    return dict(records=len(lines),doctors=31075,practice_rows=len(detail),Texas=2325,populations=51,territories_without_denominator=4)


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
        assert target.read_bytes()==paths[2].read_bytes()
        with Connection(hp.endpoint,str(paths[INPUT])) as origin, Connection(hp.endpoint,str(target)) as result_db:
            def src(q): return read(origin,q)
            def dst(q): return read(result_db,q)
            numbers = audit(src,dst,xml,params,hp,paths)
    summary = dict(dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
