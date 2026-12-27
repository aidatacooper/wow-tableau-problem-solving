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


W,H,DASH = 1000,800,'UK election'
INPUT=0
REQUIRED_PARAMS=["Select region","Sort panels by","Find constituency"]

def audit(src,dst,xml,params,hp,paths):
    import csv
    lookup={}
    for year,p in zip(['2015','2017'],paths[1:]):
        with p.open(encoding='cp1252',newline='') as stream:
            for q in csv.DictReader(stream):lookup[year,q['ONS ID']]=q
    assert len(lookup)==1300
    facts=src('select "ons_id","region_name","constituency_name","Pivot Field Names","Pivot Field Values","valid_votes","Table Name" from @')
    assert len(facts)==5200
    archive={};revisions={}
    for code,g,k,party,v,n,file in facts:
        yr=file[3:7]
        seat=lookup[yr,code]
        updated=int(seat[{'Ld':'LD','Snp':'SNP'}.get(party,party)])
        if (updated,int(seat['Valid votes']))!=(v or 0,n):
            delta=revisions.setdefault(k,{'year':yr,'id':code,'valid':[n,int(seat['Valid votes'])]})
            if updated!=(v or 0):delta[party]=[v,updated]
        if v is not None:archive[code,yr,party]=(k,g,v,n)
    assert set(revisions)=={'Ipswich','Dulwich and West Norwood','Milton Keynes North','Milton Keynes South','South Ribble'}
    assert len(archive)==3925
    data=dst('select "ONS","Year label","Party","District","Area","Votes","Ballots" from @')
    assert len(data)==len(archive)
    for code,y,p,k,g,v,n in data:
        assert archive.pop((code,y,p))==(k,g,v,n)
        assert p!='Snp' or g=='Scotland'
    assert not archive and len({r[0] for r in data})==647
    for col in ['RName','RCon','RLab','RLd','RSnp','RHighest']:
        for total,positions,hi in dst(f'select count(distinct "District"),count(distinct "{col}"),max("{col}") from @ group by "Area"'):assert total==positions==hi+1
    return dict(records=len(data),constituencies=650,available=647,changes=revisions)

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
