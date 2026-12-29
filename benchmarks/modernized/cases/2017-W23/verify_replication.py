"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict, Counter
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


W,H,DASH=800,735,'national parks'
INPUT=0
REQUIRED_PARAMS=["Highlight a Park"]

def audit(src,dst,xml,params,hp,paths):
    from collections import defaultdict
    import json
    lock=json.loads((ROOT/'inputs/source-lock.json').read_bytes())
    d=lock['tde_detail']
    assert d['exceptAll']==[0,0] and d['rows']==20883 and d['columns']==9
    assert d['source']==sha256(paths[1].read_bytes()).hexdigest() and d['hyper']==lock['extracted_data'][0]['sha256']
    base=src('''select "Park Type (copy)","Park Type","Year",sum("Recreation Visitors"),rank() over(partition by "Year" order by sum("Recreation Visitors") desc),"Park Name (group)" from @ where "Park Type" in ('National Historical Park','National Park') group by 1,2,3,6''')
    bykey={(name,int(year)):(kind,v,r,'Other' if g=='Others' else g) for name,kind,year,v,r,g in base}
    rows=dst('select * from @')
    assert len(base)==len(bykey)==len(rows)==6336
    for name,kind,yk,year,v,r,g,scale in rows:
        assert int(yk)==year and scale=='Rank'
        assert bykey.pop((name,year))==(kind,v,r,g)
    parks={x[0] for x in rows}
    assert len(parks)==97
    assert len(xml.findall('worksheets/worksheet'))==1
    ws = xml.find('worksheets/worksheet')
    lines = ws.findall('.//reference-line')
    assert len(lines) == 8
    assert not any(c.get('caption', '').startswith('Grid ') for c in xml.findall('.//column'))
    expected = {1925, 1950, 1975, 2000, 1, 25, 50, 75}
    for line in lines:
        value = int(line.get('value'))
        expected.remove(value)
        axis = line.get('axis-column')
        assert line.get('formula') == 'constant' and line.get('scope') == 'per-table'
        assert axis and line.get('value-column') == axis
        assert axis in ws.findtext('./table/cols' if value > 100 else './table/rows')
        assert line.get('label-type') == 'custom'
        assert line.get('label') == str(value) + ('' if value > 100 else 'st' if value == 1 else 'th')
    assert not expected
    assert len(xml.findall('worksheets/worksheet/layout-options/title/formatted-text/run'))>=2
    assert set(c.get('value').strip('"') for c in params['Highlight a Park'].findall('members/member'))==parks|{'(None)'}
    return dict(rows=len(rows),parks=len(parks),years=len(set(r[3] for r in rows)),visitors=int(sum(r[4] for r in rows)),zero=sum(r[4]==0 for r in rows))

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
