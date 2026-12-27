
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
        b=src('''select "Product Sub-Category",date_trunc('week',"Order Date")::date,count("Product Name") from @ group by 1,2''')
        by={}
        for cat,day,count in b:by.setdefault(cat,{})[__import__("datetime").date(day.year,day.month,day.day).toordinal()]=count
        a=dst('select * from @')
        assert len(by)==17 and len(a)==len(b)==len({(row[0],row[1]) for row in a})
        for cat,w,n,*counts in a:
            t=by[cat];end=min(t)+w*7
            assert n==t[end]
            seq=[t[k] for k in sorted(t) if k<=end]
            assert counts==[sum(seq[-size:]) for size in range(8,53)]
        last=max((r for r in a if r[0]=='Binders and Binder Accessories'),key=lambda r:r[1])
        assert last[2]==4 and last[3+13-8]==65
        print('Last week',last[1],'sold',last[2],'rolling 13',last[8])
        print(len(a)*45,'window counts verified')
