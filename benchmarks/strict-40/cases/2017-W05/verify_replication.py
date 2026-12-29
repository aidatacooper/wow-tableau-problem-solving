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
        print(schema.to_text())
        assert schema.schema_available and not schema.errors, schema.to_text()
        assert root.find('dashboards/dashboard') is not None
        assert root.find('.//zone[@type-v2="paramctrl"]') is not None
        assert root.find('.//customized-tooltip') is not None
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')

def business(root, raw, built):
    stats = ['Attempts','Completions','Interceptions','Touchdowns','Yards']
    param = root.find('datasources/datasource[@name="Parameters"]/column')
    assert json.loads(param.get('value')) == 'Touchdowns'
    assert {json.loads(n.get('value')) for n in param.findall('members/member')} == set(stats)
    assert {m.get('class') for m in root.findall('.//mark')} >= {'GanttBar','Circle','Text'}
    assert root.find('.//encodings/size') is not None
    assert not any('Player' in a.get('column','') for a in root.findall('.//encodings/*'))
    assert len([a for a in root.findall('datasources/datasource/column/calculation') if all(s in a.get('formula','') for s in stats)]) == 4
    actual = built.execute_list_query('SELECT * FROM "Extract"."Extract" ORDER BY 1')
    assert len(actual) == 11
    for row in actual:
        year, count, *values = row
        assert raw.execute_scalar_query(f'SELECT COUNT(DISTINCT "Player") FROM "Extract"."Extract" WHERE "Sheet"={int(year)}') == count
        for i, col in enumerate(['Att','Comp','Int','TD','Yds']):
            sample = [v for v, in raw.execute_list_query(f'SELECT "{col}" FROM "Extract"."Extract" WHERE "Sheet"={int(year)} ORDER BY 1')]
            quartiles = []
            for q in (1,2,3):
                j, frac = divmod((count-1)*q, 4)
                quartiles.append(sample[j] + frac*(sample[j+1]-sample[j])/4)
            inside = count - sum(v < quartiles[0] or v > quartiles[2] for v in sample)
            assert values[4*i:4*i+4] == quartiles+[inside]
    print(actual[0], actual[-1])


if __name__ == "__main__":
    verify()


# The native-model check above also runs on a fresh isolated rebuild.
if __name__ == '__main__':
    import sys
    from pathlib import Path
    case_dir = Path(__file__).resolve().parent
    if (case_dir / 'evidence/batch-ready.json').exists():
        sys.path.insert(0, str(case_dir.parents[1]))
        from scripts.check_twenty_native import verify_receipt
        verify_receipt(case_dir)
        print('cloud-data passed')
