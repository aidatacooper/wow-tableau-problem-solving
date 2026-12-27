
from pathlib import Path
from tempfile import TemporaryDirectory
import json, zipfile, math, hashlib
from tableauhyperapi import HyperProcess, Connection, Telemetry
from cwtwb.validator import load_workbook_root,validate_against_schema

root=Path(__file__).resolve().parent
book=root/'outputs/replicated-workbook.twbx'
data,=json.loads((root/'inputs/source-lock.json').read_bytes())['extracted_data']
path=root/data['file']
assert hashlib.sha256(path.read_bytes()).hexdigest()==data['sha256']
twb=load_workbook_root(book)
check=validate_against_schema(twb)
assert check.schema_available and not check.errors, check.errors
assert twb.findall('dashboards/dashboard') and twb.findall('worksheets/worksheet')
def same(a,b):
    assert a.keys()==b.keys(),(len(a),len(b),list(a.keys()-b.keys())[:3],list(b.keys()-a.keys())[:3])
    for k,val in a.items():
        assert math.isclose(float(val),float(b[k]),rel_tol=1e-8,abs_tol=1e-6),(k,val,b[k])

with TemporaryDirectory() as tmp,zipfile.ZipFile(book) as z,HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,parameters={'log_config':''}) as hp:
    db_file,=[x for x in z.namelist() if x.endswith('.hyper')]
    m=Path(tmp)/'test.hyper'
    m.write_bytes(z.read(db_file))
    with Connection(hp.endpoint,str(path)) as source, Connection(hp.endpoint,str(m)) as replica:
        src=lambda q:source.execute_list_query(q.replace('@','"Extract"."Extract"'))
        dst=lambda q:replica.execute_list_query(q.replace('@','"Extract"."Extract"'))
        a=dst('select * from @ where "Choice" is not null')
        b=src('select "Sub-Category","Ship Mode","Profit","Sales" from @')
        groups={}
        for s,m,p,v in b:
            r=groups.setdefault((s,m),[0,0]);r[0]+=p;r[1]+=v
        margins={k:p/v for k,(p,v) in groups.items()}
        assert len(a)==68*8
        for mode in {m for s,m in margins}:
            for direction in ['Ascending','Descending']:
                z=[r for r in a if r[0]==mode and r[1]==direction]
                same(margins,{(r[2],r[3]):r[6] for r in z})
                seq=[r[6] for r in sorted(z,key=lambda r:r[4]) if r[3]==mode]
                assert seq==sorted(seq,reverse=direction=='Descending')
                assert all(r[5].startswith('1')==(r[3]==mode) for r in z)
                assert min(z,key=lambda r:r[4])[2]==z[0][8]
        b=src('''select "Sub-Category","Ship Mode",date_trunc('month',"Order Date")::date,sum("Profit")/sum("Sales") from @ group by 1,2,3 having sum("Sales")<>0''')
        same({(s,m,str(d)):p for s,m,d,p in b},{(r[2],r[3],str(r[9])):r[10] for r in dst('select * from @ where "Choice" is null')})
        print('8 views, 544 cells')


# Bind the evidence only to the published package. Isolated builds omit the marker.
if __name__ == '__main__':
    from pathlib import Path
    import hashlib
    import json
    case_root = Path(__file__).resolve().parent
    marker = case_root / 'evidence/batch-ready.json'
    print('native-model passed')
    if marker.exists():
        def load_record(path):
            return json.loads(path.read_bytes())

        def fingerprint(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()

        cloud = load_record(case_root / 'evidence/rest.json')
        sha = fingerprint(case_root / 'outputs/replicated-workbook.twbx')
        assert sha == load_record(marker)['sha256'] == cloud['sha256']
        assert cloud['name'].endswith(sha[:16])
        assert cloud['exports'][0]['tag'] == 'default'
        for export in cloud['exports']:
            for kind in ['png', 'csv']:
                entry = export[kind]
                output = case_root / 'outputs' / entry['file']
                assert output.stat().st_size and fingerprint(output) == entry['sha256']
        print('cloud-export passed')
