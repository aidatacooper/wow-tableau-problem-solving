"""Recalculate business measures from locked inputs and test the actual packaged model."""
from pathlib import Path
from collections import defaultdict, Counter
from datetime import date, timedelta
import json
from hashlib import sha256
from math import isclose
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from tableauhyperapi import Connection, HyperProcess, Telemetry
from cwtwb.validator import validate_against_schema, load_workbook_root

ROOT = Path(__file__).resolve().parent
PACKAGE = ROOT / 'outputs/replicated-workbook.twbx'
TABLE = '"Extract"."Extract"'


def query(conn, fields, tail=''):
    return conn.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def same(a, b):
    assert isclose(a, b, rel_tol=1e-8, abs_tol=1e-8), (a, b)


def verify():
    source,buttons = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / source['file']
    assert sha256(path.read_bytes()).hexdigest() == source['sha256']
    result = validate_against_schema(load_workbook_root(PACKAGE))
    assert result.schema_available and not result.errors, result.errors
    with TemporaryDirectory() as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert root.findall('dashboards/dashboard') and root.findall('worksheets/worksheet')
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)



def business(root,raw,built):
    import csv,base64
    assert [u.get('name') for u in root.findall('dashboards/dashboard')]==['Valentine','Gift choices']
    assert len(root.findall('worksheets/worksheet'))==6
    assert len(root.findall('.//mark[@class="Polygon"]'))==2
    assets=json.loads((ROOT/'inputs/source-lock.json').read_bytes())['extracted_data'][1]
    f=ROOT/assets['file'];assert sha256(f.read_bytes()).hexdigest()==assets['sha256']
    with f.open(encoding='utf8') as stream, ZipFile(PACKAGE) as z:
        for meta,(cur,other) in zip(csv.DictReader(stream),[('Valentine','Gift choices'),('Gift choices','Valentine')],strict=True):
            button=root.find(f"dashboards/dashboard[@name='{cur}']//button")
            ident=root.find(f"windows/window[@name='{other}']/simple-id").get('uuid')
            assert ident in button.get('action')
            assert z.read(button.findtext("button-visual-state/image-path"))==base64.b64decode(meta['Content'])
    data={(str(y or 'Heart'),' '.join(k.split())):v for y,k,v in query(raw,'"Year","Pivot Field Names","Pivot Field Values"')}
    gifts=sorted({k for y,k in data})
    assert len(data)==84 and len(gifts)==7
    from math import pi,sin,cos
    records=query(built,'*')
    assert len(records)==84
    for panel,year,item,rate,x,y in records:
        same(rate,data[year,item])
        assert panel==('Card' if year=='Heart' else 'Survey')
        angle=2*pi*(1+gifts.index(item))/7
        same(x,-rate*sin(angle));same(y,rate*cos(angle))
    print('核过两页、双向图片导航、六张表、77 个调查值和 7 个贺卡顶点。')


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
