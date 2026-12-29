"""Reconcile the packaged Hyper table against the locked source and check the TWB."""
from collections import defaultdict
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from lxml import etree
from cwtwb import validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

ROOT = Path(__file__).resolve().parent
TABLE = '"Extract"."Extract"'


def verify():
    source, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / source['file']
    assert sha256(path.read_bytes()).hexdigest() == source['sha256']
    with TemporaryDirectory(dir=ROOT/'outputs') as tmp, ZipFile(ROOT/'outputs/replicated-workbook.twbx') as z:
        root = etree.fromstring(z.read('replicated-workbook.twb'))
        result = validate_against_schema(root)
        assert result.schema_available and not result.errors, result.errors
        print('XSD compatibility warnings:', result.compatibility_warnings)
        assert root.find('./dashboards/dashboard') is not None
        assert not root.xpath('//add-in|//mark[@class="VizExtension"]|//zone[@type-v2="bitmap"]')
        assert root.xpath('//connection[contains(@dbname,"model.hyper")]')
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                check(root, raw, built)
    print('XSD, native structure and data passed')


def check(root, raw, built):
    ws, = root.findall('./worksheets/worksheet')
    assert ws.find('.//mark').get('class') == 'Bar'
    assert 'Quarter' in ws.findtext('table/cols') and 'Share' in ws.findtext('table/rows')
    assert 'Band' in ws.find('.//encodings/color').get('column')
    totals = defaultdict(lambda: defaultdict(float))
    for d, sub, sales in raw.execute_list_query(f'SELECT "Order Date", "Product Sub-Category", "Sales" FROM {TABLE}'):
        totals[f'{d.year} Q{(d.month+2)//3}'][sub] += sales
    pairs = set()
    for q, band, value, three, five in built.execute_list_query(f'SELECT * FROM {TABLE}'):
        values = sorted(totals[q].values(), reverse=True)
        assert isclose(three, sum(values[:3])/sum(values))
        assert isclose(five, sum(values[:5])/sum(values))
        assert isclose(value, {'Top 3':three,'Ranks 4–5':five-three}[band])
        assert (q,band) not in pairs
        pairs.add((q,band))
    assert len(pairs) == 2*len(totals) == 32
    title = ''.join(root.find('./dashboards/dashboard').itertext())
    assert all(t in title for t in ('2015 Q4','41.8%','59.2%'))


if __name__ == '__main__':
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
