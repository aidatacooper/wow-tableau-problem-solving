"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict
from hashlib import sha256
from math import ceil, isclose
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


W,H,DASH=800,800,'Small multiple grids'
INPUT=0
REQUIRED_PARAMS=[]

def audit(src,dst,xml,params,hp,paths):
    figures=defaultdict(float)
    for category,name,sales in src('select "Category","Sub-Category","Sales" from @'):
        if category=='Office Supplies':
            figures[name]+=sales
    total=sum(figures.values())
    raw=dst('select * from @ order by 1,2')
    assert len(raw)==54
    tiles=[]
    for item in sorted(figures,key=lambda t:-figures[t]):
        rows=[r for r in raw if r[2]==item]
        assert len(rows)==6 and len(set(r[1] for r in rows))==1
        r,c,item,sales,share,filled,label,empty,blue=rows[0]
        assert label==item+' ('+str(filled)+'%)' and not (empty or blue)
        for j,row in enumerate(rows[1:]):
            a=max(0,min(20,filled-(4-j)*20))
            assert int(row[0])==int(r)+j+1 and row[6]=='' and row[7]=='●'*(20-a) and row[8]=='●'*a
        base='\n'.join(z[7]+z[8] for z in rows[1:])
        cut=len(base)-filled-(filled-1)//20
        tiles.append((int(r)//6,c,item,sales,share,filled,f'({filled}%)',base[:cut],base[cut:]))
    assert len(tiles)==len(figures)==9
    assert len(xml.findall('worksheets/worksheet'))==1
    assert {m.get('class') for m in xml.findall('.//panes/pane/mark')}=={'Text'}
    for k,(r,c,item,sales,share,filled,label,empty,blue) in enumerate(tiles):
        assert (int(r),int(c))==divmod(k,3)
        assert item==sorted(figures,key=lambda t:-figures[t])[k]
        close(sales,figures[item]);close(share,figures[item]/total)
        assert filled==ceil(100*figures[item]/total) and label==f'({filled}%)'
        assert (empty+blue).splitlines()==['●'*20]*5
        assert blue.count('●')==filled
        assert empty.count('●')==100-filled
        assert blue.endswith('●')
    assert [r[5] for r in tiles]==[32,29,15,11,7,4,3,2,1]
    return dict(panels=len(tiles),dots=900,sales=round(total,2),ceiling=[r[5] for r in tiles])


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
