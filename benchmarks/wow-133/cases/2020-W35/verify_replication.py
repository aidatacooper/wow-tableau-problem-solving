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


W,H,DASH = 1366,768,'Bivariate map'
INPUT=1
CONNECTION=dict(tables=[dict(name=k) for k in ['Extract','IncomeData','LaborData']],relationships=[dict(left='Extract',right=k,keys=[('FIPS',f)]) for k,f in [('IncomeData','Income key'),('LaborData','Rate key')]])
ACTION_ONLY=["Year"]
REQUIRED_PARAMS=["Year"]

def audit(src,dst,xml,params,hp,paths):
    from statistics import median
    from collections import defaultdict
    with Connection(hp.endpoint,str(paths[1])) as conn:
        tabs={len(conn.catalog.get_table_definition(k).columns):str(k) for k in conn.catalog.get_table_names('Extract')}
        income=dict(conn.execute_list_query('select * from '+tabs[2]))
        rates={(str(y),k):p for y,p,k in conn.execute_list_query('select * from '+tabs[3])}
        geo={sc+cc:(s,c)for cc,s,c,sc in conn.execute_list_query('select * from '+tabs[4])}
    assert '00' in geo and '0' not in geo and '0'in income
    assert len(geo)==3275 and len(rates)==65500
    def analyze(pairs,it):
        vals=defaultdict(list)
        for k,x in pairs:
            if k in geo and x is not None:vals[geo[k]].append(x)
        ordered=sorted(it(ls)for ls in vals.values())
        def cut(q):
            left,rem=divmod(q*(len(ordered)-1),4)
            return ((4-rem)*ordered[left]+rem*ordered[left+1])/4
        return [cut(1),cut(3),median(x for ls in vals.values()for x in ls)]
    inc=analyze(income.items(),sum)
    assert inc==[43779.5,58997.5,50738]
    years=sorted({v for v,k in rates})
    byyear={y:analyze(((k,r)for (v,k),r in rates.items()if v==y),median) for y in years}
    assert len(years)==20 and byyear['2009'][2]==8.8 and byyear['2019'][2]==3.7
    allowed={k for k,(state,county) in geo.items() if int(k)%1000!=0 and state!='PR' and income.get(k) is not None}
    expected={(y,k) for (y,k),r in rates.items() if k in allowed and r is not None}
    rows=dst('select "Period","FIPS","State","County","Income","Income low","Income high","Median income","Rate","Rate low","Rate high","Median rate" from @ join "Extract"."IncomeData" on "FIPS"="Income key" join "Extract"."LaborData" on "FIPS"="Rate key"')
    assert len(rows)==len(expected)==62756
    for y,k,s,c,v,a,b,m,p,l,h,r in rows:
        expected.remove((y,k))
        assert (('AK','Wrangell City and Borough') if k=='2275'else geo[k])==(s,c) and s!='PR'
        assert v==income[k]and rates[y,k]==p
        assert all(isclose(x,y1,abs_tol=1e-10)for x,y1 in zip([a,b,m,l,h,r],inc+byyear[y]))
    assert not expected
    assert len(xml.findall('.//object-graph/relationships/relationship'))>=2
    assert len(xml.findall('actions/edit-parameter-action'))==2
    assert len(xml.findall('actions/edit-parameter-action/clear-option[@type="assign-fixed-value"]'))>=1
    for n in ['Lower 48','AK','HI']:
        w=xml.find("worksheets/worksheet[@name='"+n+"']")
        tool=w.find('.//customized-tooltip')
        assert tool is not None and ''.join(tool.itertext()).count('25th -')==2 and ''.join(tool.itertext()).count('75th -')==2
    return dict(records=len(rows),counties2019=sum(item[0]=='2019'for item in rows),income=inc,rate=byyear)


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
