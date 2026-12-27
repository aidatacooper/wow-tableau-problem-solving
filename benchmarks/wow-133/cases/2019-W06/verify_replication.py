"""Check native workbook structure, packaged data and frozen REST captures separately."""
import csv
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


def rows(name):
    with (OUT / ('cloud-' + name + '.csv')).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def number(text):
    return float(text.replace(',', '').replace('$', '').replace('£', ''))


def verify():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_bytes())
    source, = lock['extracted_data']
    path = CASE / source['file']
    assert digest(path) == source['sha256']
    with TemporaryDirectory(dir=OUT) as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')
    result = validate_against_schema(load_workbook_root(PACKAGE))
    assert result.schema_available and not result.errors, result.errors


from collections import defaultdict
from datetime import date, timedelta
from math import isclose
from cwtwb.validator import validate_against_schema, load_workbook_root

TABLE = '"Extract"."Extract"'


def query(conn,fields,tail=''):
    return conn.execute_list_query('SELECT '+fields+' FROM '+TABLE+' '+tail)


def business(root,raw,built):
    basket = root.find('.//worksheet[@name="Basket"]')
    tip = root.find('.//worksheet[@name="Forest"]//customized-tooltip/formatted-text/run[last()]').text
    assert '<Sheet name="Basket"' in tip and tip.count('[none:Order ID:nk]') == 1 and 'Region' not in tip
    action, = [f for f in basket.findall('.//filter') if f.get('column').endswith('[Tooltip (Order ID)]')]
    assert action.find('groupfilter').get('level') == '[Order ID]'
    scope, = [f for f in basket.findall('.//filter') if f.get('column').endswith('[none:Region:nk]')]
    member, = scope.findall('groupfilter')
    assert member.get('function') == 'member' and member.get('member') == '"All"'
    assert basket.find('.//encodings/lod').get('column').endswith('[none:Order ID:nk]')
    assert all(q in basket.find('table/rows').text for q in ['[none:Sub-Category:nk]',next(c.get('name')[1:-1] for c in root.iter('column') if c.get('caption')=='Units')])
    assert {t.get('column').split('.')[-1] for t in basket.findall('.//encodings/text')} == {'[sum:Sales:qk]'} and any('[sum:Quantity:qk]' in x.get('column','') for x in basket.findall('.//encodings/*'))

    fields = '"Order ID", "Sub-Category", SUM("Sales"), SUM("Quantity")'
    products = defaultdict(dict)
    for order, product, sales, qty in query(raw, fields, 'GROUP BY 1,2'):
        products[order][product] = (sales, qty)
    exported = defaultdict(dict)
    for order, product, sales, qty in query(built, fields, '''WHERE "Region" = 'All' GROUP BY 1,2'''):
        exported[order][product] = (sales, qty)
    assert exported.keys() == products.keys()
    source = query(raw,'"Order ID", "Region", SUM("Sales"), SUM("Quantity")','GROUP BY 1,2')
    expected = {(o,g):(v,q) for o,r,v,q in source for g in ['All',r]}
    assert len(expected) == 2 * len(source) == 2 * len(products), 'Order ID must identify one region'
    rows = query(built,'"Order ID", "Region", "Week", "Segment", "Position", "Orders", SUM("Sales"), SUM("Quantity")','GROUP BY 1,2,3,4,5,6')
    assert len(rows)==len(expected)
    trees = defaultdict(list)
    for o,g,w,s,rank,n,sales,qty in rows:
        v,q=expected.pop((o,g))
        items = exported[o]
        assert items.keys() == products[o].keys(), (o, g)
        for product, (amount, units) in items.items():
            price, count = products[o][product]
            assert isclose(amount, price) and units == count, (o, g, product)
        assert isclose(sales,v) and qty==q, (o, g)
        assert isclose(sum(a for a, _ in items.values()), sales), (o, g)
        assert sum(u for _, u in items.values()) == qty, (o, g)
        trees[g,s,str(w)].append((rank,sales,n))
    for group in trees.values():
        assert [r for r,v,n in sorted(group)]==list(range(1,len(group)+1))
        assert [v for r,v,n in sorted(group)]==sorted([v for r,v,n in group],reverse=True)
        assert all(n==len(group) for r,v,n in group)
    print(len(source),'orders',len(trees),'trees',sum(map(len, exported.values())),'basket rows',len(rows),'scope checks')


if __name__ == '__main__':
    verify()


# The native-model check above also runs on a fresh isolated rebuild.
if __name__ == '__main__':
    import sys
    from pathlib import Path
    case_dir = Path(__file__).resolve().parent
    if '--native-only' not in sys.argv and (case_dir / 'evidence/batch-ready.json').exists():
        sys.path.insert(0, str(case_dir.parents[1]))
        from scripts.check_twenty_native import verify_receipt
        verify_receipt(case_dir)
        print('cloud-data passed')
