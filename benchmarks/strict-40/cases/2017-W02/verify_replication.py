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

from math import isclose


def business(root, raw, built):
    param = root.find('datasources/datasource[@name="Parameters"]/column')
    domains = {json.loads(n.get('value')) for n in param.findall('members/member')}
    assert domains == {'All','Furniture','Office Supplies','Technology'} and json.loads(param.get('value')) == 'All'
    sheets = root.findall('worksheets/worksheet')
    assert len(sheets)==5 and all(s.find('.//filter') is not None for s in sheets)
    assert {m.get('class') for m in root.findall('.//mark')} >= {'Shape','Line','Circle','Bar','Text'}
    assert len(root.findall('.//customized-tooltip')) >= 3
    assert any('Parameters' in c.get('formula','') and 'Department' in c.get('formula','') for c in root.findall('.//calculation'))
    icons = set()
    for dept in sorted(domains):
        condition = '' if dept=='All' else f'''WHERE "Product Category"='{dept}' '''
        src = ' FROM "Extract"."Extract" '+condition
        dst = f''' FROM "Extract"."Extract" WHERE "Department"='{dept}' AND '''
        months = raw.execute_list_query('''SELECT CAST(DATE_TRUNC('month',"Order Date") AS DATE),SUM("Sales")'''+src+' GROUP BY 1 ORDER BY 1')
        actual = built.execute_list_query('''SELECT "Month","Sales","Latest","Summary"'''+dst+'''"Panel"='Trend' ORDER BY 1''')
        assert len(actual)==len(months)==48
        assert all(m==row[0] and isclose(s,row[1]) for (m,s),row in zip(months,actual))
        assert all(row[2] is None for row in actual[:-1]) and isclose(actual[-1][2],months[-1][1])
        assert {r[3] for r in actual} == {f'Sales in December 2015 were £{months[-1][1]:,.0f}'}
        top = raw.execute_list_query('SELECT "Product Sub-Category",SUM("Sales"),SUM("Profit")'+src+' GROUP BY 1 ORDER BY 2 DESC LIMIT 5')
        ranked = built.execute_list_query('SELECT "Category","Sales","Profit"'+dst+'''"Panel"='Rank' ORDER BY 2 DESC''')
        assert len(ranked)==len(top)
        for a,b in zip(top,ranked):
            assert a[0]==b[0] and isclose(a[1],b[1]) and isclose(a[2],b[2])
        icon = built.execute_list_query('SELECT "X","Y"'+dst+'''"Panel"='Icon' ORDER BY "Stroke","Step"''')
        assert bool(icon)==(dept!='All')
        if icon: icons.add(dept)
        print(dept,actual[-1][3],top[0],len(top))
    assert icons == {'Technology','Furniture','Office Supplies'}
    assert root.find('.//encodings/shape') is not None
    for tip in root.findall('.//customized-tooltip'):
        assert '£' in ''.join(tip.itertext())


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
