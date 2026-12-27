"""Check native workbook structure, packaged data."""
from cwtwb.validator import validate_against_schema
from lxml import etree
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
OUT = CASE / 'outputs'
PACKAGE = OUT / 'replicated-workbook.twbx'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_bytes())
    source, = lock['extracted_data']
    path = CASE / source['file']
    assert digest(path) == source['sha256']
    with TemporaryDirectory(dir=OUT) as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        schema = validate_against_schema(etree.fromstring(z.read('replicated-workbook.twb')))
        assert schema.schema_available and not schema.errors, schema.to_text()
        assert root.find('dashboards/dashboard') is not None
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')

from collections import defaultdict


from math import isclose
from collections import Counter
from datetime import date, timedelta

TABLE = '"Extract"."Extract"'


def business(root, raw, built):
    assert root.find('dashboards/dashboard').get('name') == 'Bollinger bands'
    assert root.find('worksheets/worksheet/table/panes/pane/mark') is not None
    full = built.execute_list_query('SELECT * FROM ' + TABLE)
    rows=[r[:7] for r in full if r[7]=='']
    extras=sorted((r for r in full if r[7]),key=lambda r:(r[0],r[2],r[7],r[1]))
    assert len(extras)==2*(len(rows)//4-100)
    assert all(x[3]=='Close' and x[7]==y[7] and x[1]<y[1] and y[4:7]==x[8:11] for x,y in zip(extras[::2],extras[1::2]))
    # Independent rolling calculation on the raw history, using sums of squares.
    values = defaultdict(list)
    for close,dt in raw.execute_list_query('SELECT * FROM '+TABLE):
        day = date(dt.year,dt.month,dt.day)
        values['Daily',day].append(close)
        values['Weekly',day-timedelta(days=day.isoweekday()%7)].append(close)
    expected = {}
    for grain in ('Daily','Weekly'):
        history = []
        for _,dt in sorted(k for k in values if k[0]==grain):
            v = values[grain,dt]
            history.append(sum(v)/len(v))
            for n in range(1,51):
                seq=history[-(1+n):]
                mu=sum(seq)/len(seq)
                s=(sum((x-mu)**2 for x in seq)/(len(seq)-1))**.5 if len(seq)>1 else None
                expected[grain,dt,n]=(history[-1],mu,s)
    seen = defaultdict(set)
    for grain,dt,n,curve,close,mid,sigma in rows:
        key = grain,date(dt.year,dt.month,dt.day),n
        v,mu,s = expected[key]
        assert isclose(v,close) and isclose(mu,mid)
        assert (s is None and sigma is None) or isclose(s,sigma,abs_tol=1e-9)
        seen[key].add(curve)
    assert len(rows)==4*len(expected) and len(seen)==len(expected)
    assert all(v=={'Close','Low','High','Mean'} for v in seen.values())
    assert len(root.findall('.//zone[@type-v2="paramctrl"]')) == 3


if __name__ == "__main__":
    verify()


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
