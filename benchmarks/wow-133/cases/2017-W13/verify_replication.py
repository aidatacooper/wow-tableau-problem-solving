"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict
from hashlib import sha256
from math import log10, isclose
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


W,H,DASH=800,600,'Benford indicators'
INPUT=0
REQUIRED_PARAMS=['Choose a Metric']

def audit(src,dst,xml,params,hp,paths):
    results=dst('select * from @')
    assert len(results)==72 and len(xml.findall('.//reference-line'))>=2
    assert not any('FIXED' in c.get('formula','').upper() for c in xml.findall('.//calculation'))
    stats={}
    for metric in sorted({r[0] for r in results}):
        col='Population Total' if metric=='Population' else metric
        a=100 if metric in ('Infant Mortality Rate','Birth Rate') else 1
        rows=src(f'''select "Country","{col}" from @ where "Year">='2010-01-01' and "Year"<'2011-01-01' ''')
        tally=defaultdict(set)
        for country,v in rows:
            if v is None or v<=0:continue
            digits=format(v*a,'.8f').split('.')[0]
            if digits[0]!='0':tally[digits[0]].add(country)
        denom=sum(len(g) for g in tally.values())
        stats[metric]=denom
        part=[r for r in results if r[0]==metric]
        assert {r[1] for r in part}==set('123456789')
        close(sum(r[4] for r in part),1)
        close(sum(r[6] for r in part),1)
        for field,digit,n,count,p,lo,expected,hi,question in part:
            assert n==len(tally[digit]) and count==denom
            close(p,n/count)
            close(expected,log10(1+int(digit))-log10(int(digit)))
            close(lo,expected*0.8)
            close(hi,expected*1.2)
            assert metric.lower() in question
    assert stats['Population']==208 and next(r[2] for r in results if r[:2]==['Population','1'])==60
    return dict(metrics=len(stats),frequencies=len(results),countries=stats,leading_one=60)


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
