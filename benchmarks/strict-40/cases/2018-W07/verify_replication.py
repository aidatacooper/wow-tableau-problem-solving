"""Check native workbook structure, packaged data and frozen REST captures separately."""
from cwtwb import validate_against_schema
from collections import defaultdict
from math import isclose
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from lxml import etree as ET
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
        schema = validate_against_schema(root)
        assert schema.schema_available and not schema.errors, schema.errors
        print('XSD', schema.schema_version, schema.compatibility_warnings)
        assert root.find('./dashboards/dashboard//zone[@name="' + NAME + '"]') is not None
        ws = root.find('./worksheets/worksheet[@name="' + NAME + '"]')
        assert ws.find('.//mark[@class="Bar"]') is not None
        assert root.find('.//column[@caption="Cell width"]').get('name').strip('[]') in ws.findtext('table/cols')
        assert any(z.get('name') == NAME for z in root.findall('.//zone'))
        for item in ['rows', 'cols', 'encodings/color', 'encodings/text']:
            assert ws.find('.//' + item) is not None, item
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')

NAME = 'Sales Extremes'


def business(root, raw, built):
    totals = defaultdict(float)
    for day, cat, sub, amount in raw.execute_list_query('SELECT "Order Date", "Category", "Sub-Category", "Sales" FROM "Extract"."Extract"'):
        for month in (day.month, 13):
            totals[str(day.year), cat, sub, month] += float(amount)
    rows = built.execute_list_query('SELECT * FROM "Extract"."Extract"')
    assert len(rows) == len(set(tuple(r[:4]) for r in rows)) == 4*17*13
    view = defaultdict(dict)
    for year, cat, sub, period, observed, amount in rows:
        month = 13 if period == 'Grand Total' else int(period[:2])
        expected = totals.get((year,cat,sub,month))
        assert (observed is None) == (expected is None)
        assert isclose(amount, expected or 0) and (expected is None or isclose(observed, expected))
        if year == '2017' and cat != 'Office Supplies' and observed is not None:
            view[month][sub] = amount
    for m, cells in sorted(view.items()):
        print(m, max(cells,key=cells.get), round(max(cells.values())), min(cells,key=cells.get), round(min(cells.values())))
    assert root.find('.//table-calc[@ordering-type="Field"]') is not None
    assert len(root.findall('.//worksheet//filter')) == 2
    assert len(root.findall('.//zone[@type-v2="filter"]')) == 2
    assert root.find('.//shelf-sort-v2') is not None
    formula = next(f for f in root.xpath('//calculation/@formula') if 'WINDOW_MAX' in f)
    assert 'WINDOW_MIN' in formula and 'Observed' in formula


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
