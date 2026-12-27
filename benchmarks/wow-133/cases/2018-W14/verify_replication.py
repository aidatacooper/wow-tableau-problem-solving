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
        assert ws.find('.//mark[@class="Square"]') is not None
        for item in ['rows', 'cols', 'encodings/color', 'encodings/text']:
            assert ws.find('.//' + item) is not None, item
        check_tooltip(ws)
        model = z.extract('model.hyper', tmp)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, model) as built:
                business(root, raw, built)
    print('native-model passed')

NAME = 'Order frequency'


def check_tooltip(ws):
    deps = ws.find('table/view/datasource-dependencies')
    pane = ws.find('table/panes/pane')
    instances = {i.get('name'): i for i in deps.findall('column-instance')}
    refs = []
    for name, field, derivation in [('[attr:Basket:nk]', '[Basket]', 'Attribute'),
                                    ('[sum:Orders:qk]', '[Orders]', 'Sum'),
                                    ('[attr:Spending:nk]', '[Spending]', 'Attribute')]:
        instance = instances[name]
        assert (instance.get('column'), instance.get('derivation')) == (field, derivation)
        refs.append(f"[{deps.attrib['datasource']}].{name}")
    assert sorted(pane.xpath('encodings/tooltip/@column')) == sorted(refs)
    basket, orders, spending = (f'<{ref}>' for ref in refs)
    runs = [run.text for run in pane.findall('customized-tooltip/formatted-text/run')]
    assert runs == [orders, ' unique orders included ',basket,'Æ\n','Average sales per order','Æ\n',spending], runs

def business(root, raw, built):
    # Reconstruct each original order from the opposite side of the self join.
    products = defaultdict(dict)
    groups = defaultdict(set)
    for oid, pid, cat, amount in raw.execute_list_query('SELECT "Order ID","Product ID1","Sub-Category1","Sales1" FROM "Extract"."Extract"'):
        cat = cat.upper()
        products[cat,oid][pid] = max(float(amount), products[cat,oid].get(pid,0))
        groups[cat].add(oid)
    names = sorted(groups,key=lambda c:-len(groups[c]))
    pairs = {(a,b):groups[a]&groups[b] for a in names for b in names}
    averages = {(a,b):sum(sum(products[a,o].values()) for o in ids)/len(ids) for (a,b),ids in pairs.items()}
    rows = built.execute_list_query('SELECT * FROM "Extract"."Extract"')
    assert len(rows) == len({tuple(r[:2]) for r in rows}) == 289
    dots = set()
    for across, down, n, left, right, mark, color, basket, spending in rows:
        a,b = across[4:],down[4:]
        assert names[int(across[:2])-1] == a and names[int(down[:2])-1] == b
        assert len(pairs[a,b]) == n and isclose(left,averages[a,b]) and isclose(right,averages[b,a])
        assert (color == '#ffffff') == (a == b)
        assert basket == (a.title() if a == b else f'{a.title()} & {b.title()}')
        high, lines = [], []
        for x,y in [(a,b),(b,a)][:1 if a == b else 2]:
            high.append(averages[x,y] == max(averages[x,z] for z in names))
            note = '   • highest average sales per order' if high[-1] else ''
            lines.append(f'{x.title()}:  ${cents(averages[x,y]):,.2f}{note}')
        assert spending == '\n'.join(lines), (basket, spending, lines)
        assert mark == (f'{n:,}' if a == b else '●' if all(high) else '')
        if mark == '●':
            dots.add((a,b))
        if mark == '●' or (a,b) in [('PHONES','TABLES'),('BINDERS','PAPER'),('BINDERS','BINDERS')]:
            print(n,basket,spending)
    assert dots == {('STORAGE','COPIERS'), ('COPIERS','STORAGE')}
    print('Verified tooltip bindings and all 289 cells')
    assert len(root.xpath('/workbook/worksheets/worksheet')) == 1


def cents(value):
    from decimal import Decimal, ROUND_HALF_UP
    return Decimal(str(round(value, 10))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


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
