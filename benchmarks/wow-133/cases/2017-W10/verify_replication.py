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


W,H,DASH=650,700,'district prices'
INPUT=0
REQUIRED_PARAMS=["Select year","Select county","Change hex size"]

def audit(src,dst,xml,params,hp,paths):
    from collections import Counter
    lock=json.loads((ROOT/'inputs/source-lock.json').read_bytes())
    d=lock['tde_detail']
    assert d['exceptAll']==[0,0] and d['rows']==471716 and d['columns']==22
    assert d['source']==sha256(paths[1].read_bytes()).hexdigest() and d['hyper']==lock['extracted_data'][0]['sha256']
    avgs={c:v/n for c,n,v in src('select "County",count(*),sum("Price") from @ group by 1')}
    assert len(avgs)==6 and round(avgs['GREATER MANCHESTER'])==166962
    base=Counter((c,k,str(y),a,b,v) for c,k,y,a,b,v in src('''select "County", "District", year("Date of Transfer"),"Latitude","Longitude","Price" from @ where "Latitude" is not null and "Longitude" is not null and coalesce("Postcode Sector",'') not in ('SK13 6','SY3 6')'''))
    rows=dst('select * from @')
    assert len(rows)==470295==sum(base.values())
    assert Counter((c,k,y,a,b,v) for c,k,y,a,b,v,_,_,_ in rows)==base
    assert all(abs(avg-avgs[c])<.00001 and glyph=='Hexagon' and n==1 for c,k,y,a,b,v,avg,glyph,n in rows)
    assert not {'Street','Address','Postcode','Transaction'} & set(r.get('name','').strip('[]') for r in xml.findall('.//column'))
    formulas=' '.join(c.get('formula','') for c in xml.findall('./datasources/datasource/column/calculation'))
    assert 'HEXBINX(' in formulas and 'HEXBINY(' in formulas
    assert xml.find('.//encoding[@palette="sunrise_sunset_diverging_10_0"]') is not None
    assert xml.find('.//mark[@class="Shape"]') is not None
    return dict(rows=len(rows),excluded=d["rows"]-len(rows),counties=len(avgs),districts=len({k for c,k,*_ in rows}),avgs={k:round(v) for k,v in avgs.items()})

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
