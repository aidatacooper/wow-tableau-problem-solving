"""Recalculate the business results independently of the workbook builder."""
from collections import Counter
from datetime import date
from hashlib import sha256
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


W,H,DASH=1000,600,'headcount'
INPUT=0
REQUIRED_PARAMS=[]

def audit(src,dst,xml,result_db,hp,paths):
    import openpyxl
    book=openpyxl.load_workbook(paths[1],read_only=True,data_only=True)
    emp={int(row[0]):(row[1].date(),row[2].date() if len(row)>2 and row[2] else None) for row in list(book['employees'].values)[1:] if row and row[0]}
    dates=[row[0].date() for row in list(book['dates'].values)[1:] if row and row[0]]
    book.close()
    assert (len(emp),len(dates))==(50,387)
    combinations={(i,h,t,d) for i,(h,t) in emp.items() for d in dates}
    def vals(q):
        return [(i,h.to_date(),t.to_date() if t else None,d.to_date()) for i,h,t,d in q('select "employeeId","hireDate","termDate","date" from @')]
    full_source = vals(lambda q: result_db.execute_list_query(
        q.replace('@', '"Extract"."Employees" CROSS JOIN "Extract"."Dates"')))
    assert Counter(full_source) == Counter(combinations)
    original=vals(src)
    matched=vals(dst)
    assert len(original)==len(combinations)==19350 and combinations==set(original)
    target={(i,h,t,d) for i,h,t,d in combinations if h<=d<=(t or date.today())}
    assert len(matched)==len(target)==5947 and set(matched)==target
    assert sum(i==2 for i,h,t,d in matched)==141
    c=Counter(d for i,h,t,d in matched)
    assert c[max(c)]==29 and len(c)==328
    with Connection(hp.endpoint, str(paths[2])) as prior:
        legacy = vals(lambda q: read(prior, q))
    assert Counter(legacy) == Counter(matched)
    daily = Counter(d for _, _, _, d in legacy)
    assert c == daily and c[date(2019, 1, 1)] - c[date(2018, 12, 31)] == -8
    assert sum(t is None for _, _, t, _ in matched) > 0
    assert any(h == d for _, h, _, d in matched) and any(t == d for _, _, t, d in matched)
    fields = {c.get('caption'): c.find('calculation').get('formula')
              for c in xml.findall('./datasources/datasource/column') if c.find('calculation') is not None}
    assert fields['Latest'] == "IF [date]={FIXED : MAX([date])} THEN 'Current' ELSE 'Past' END"
    assert fields['Headcount'] == 'COUNT([employeeId])'
    assert fields['Difference'] == 'COUNT([employeeId])-LOOKUP(COUNT([employeeId]),-1)'
    relation, = xml.findall('./datasources/datasource/connection/relation[@type="join"]')
    assert relation.get('join') == 'inner'
    expr, = relation.findall('./clause/expression')
    ops = [x.get('op') for x in expr.iter('expression')]
    assert ops == ['AND', '<=', '[Employees].[hireDate]', '[Dates].[date]',
                   '>=', 'IFNULL([Employees].[termDate], TODAY())', '[Dates].[date]'], ops
    return dict(rows=len(matched),employee2=141,last=29,days=len(c),employees=len(emp),scaffold=len(dates),full_product=len(original))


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
    with TemporaryDirectory(dir=BOOK.parent) as temp, zipfile.ZipFile(BOOK) as z, HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp:
        assert z.testzip() is None
        assert len([m for m in z.namelist() if m.endswith('.twb')]) == 1
        assert not any(m.lower().endswith(('.png','.jpg','.svg','.twbx')) for m in z.namelist())
        model, = [m for m in z.namelist() if m.endswith('.hyper')]
        target = Path(temp) / 'result.hyper'
        target.write_bytes(z.read(model))
        with Connection(hp.endpoint,str(paths[INPUT])) as origin, Connection(hp.endpoint,str(target)) as result_db:
            def src(q): return read(origin,q)
            sizes = {
                str(t): result_db.execute_scalar_query(f'SELECT COUNT(*) FROM {t}')
                for t in result_db.catalog.get_table_names('Extract')
            }
            assert sizes == {'"Extract"."Employees"': 50, '"Extract"."Dates"': 387}, sizes
            assert model.endswith('staff-day.hyper')
            def dst(q):
                return result_db.execute_list_query(q.replace('@', '''
                    "Extract"."Employees" e INNER JOIN "Extract"."Dates" d
                    ON e."hireDate" <= d."date" AND COALESCE(e."termDate", CURRENT_DATE) >= d."date"'''))
            numbers = audit(src,dst,xml,result_db,hp,paths)
    summary = dict(acceptance=["native-model","package"],dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    (BOOK.parent / 'check.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
