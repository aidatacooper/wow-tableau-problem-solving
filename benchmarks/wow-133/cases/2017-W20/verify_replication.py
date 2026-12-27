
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
        a=src("""select "Order Date","Region","Order Quantity","Sales" from @""")
        s={}
        for d,r,q,v in a:
            if d.year==2015 and r in ['East','West']:
                z=s.setdefault((d.month,r),[0,0]);z[0]+=q;z[1]+=v
        b=dst('select * from @')
        assert len(b)==len(s)==24
        for m,r,q,v,p in b:
            n,t=s[m.month,r];assert n==q and abs(t-v)<0.001
        print('24 region-months, quantity and sales',s[12,'East'])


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
