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


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Monthly sales']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 1
    data = root.findall("datasources/datasource")
    field = "Month"
    # The primary data source can share the field caption with a blended source.
    refs = []
    for source in data:
        for col in source.findall("column"):
            if (col.get("caption") or col.get("name").strip("[]")) != field:
                continue
            key = col.get("name")[1:-1]
            prefix = f"[{source.get('name')}]."
            exact = f"{prefix}[none:{key}:qk]"
            if table.findtext("cols") == exact:
                assert col.get("datatype") in ("date", "datetime")
                refs.append((source.get("name"), key, exact))
    assert len(refs) == 1, refs
    source, key, exact = refs[0]
    instances = table.findall(f"view/datasource-dependencies[@datasource='{source}']/column-instance")
    bindings = {
        f"[{source}].{i.get('name')}": i.get("derivation")
        for i in instances if i.get("column") == f"[{key}]" and i.get("type") == "quantitative"
    }
    assert bindings[exact] == "None"
    ref = f"[{source}].[min:{key}:qk]"
    assert bindings[ref] == "Min"
    for pane in panes:
        assert ref in [e.get("column") for e in pane.findall("encodings/tooltip")]
        runs = pane.findall("customized-tooltip/formatted-text/run")
        dates = [r.text for r in runs if r.text and r.text.startswith("<[") and f":{key}:" in r.text]
        assert dates == [f"<{ref}>"], dates


def verify():
    verify_date_tooltip(Path(__file__).resolve().parent / "outputs" / "replicated-workbook.twbx")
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
    orders = defaultdict(list)
    for person,d,amount in raw.execute_list_query(f'SELECT "Customer Name","Order Date","Sales" FROM {TABLE}'):
        orders[person].append((d.year,d.month,amount))
    end = max(y for rows in orders.values() for y,m,v in rows)
    expected = defaultdict(float)
    counts = defaultdict(set)
    for person, rows in orders.items():
        first, last = min(rows)[0], max(rows)[0]
        for group, year in [('Gained',first),('Lost',last)]:
            if group == 'Lost' and year == end:
                continue
            counts[group,year].add(person)
            for y,m,v in rows:
                expected[person,y,m,group,year] += v
    monthly = defaultdict(float)
    for person,d,amount,group,year in built.execute_list_query(f'SELECT * FROM {TABLE}'):
        assert d.day == 1 and isclose(amount,expected.pop((person,d.year,d.month,group,int(year))))
        monthly[group,year,d.year,d.month] += amount
    assert not expected
    print(sorted((k,len(v)) for k,v in counts.items()))
    assert [len(counts[k]) for k in sorted(counts)] == [634,129,27,5,7,30,126]
    print('Samples',monthly['Lost','2014',2014,12],monthly['Gained','2012',2012,1],len(monthly))
    assert len(root.xpath('//worksheet//mark[@class="Bar"]')) == 2
    assert len(root.xpath('//worksheet//mark[@class="Line"]')) == 1
    assert len(root.xpath('//edit-parameter-action')) == 2
    assert len(root.xpath('//worksheet/table/view/filter')) == 4
    for mode in ['Gained','Lost']:
        ws = root.find(f'./worksheets/worksheet[@name="{mode}"]')
        assert 'cntd:Customer' in ws.findtext('table/rows') and 'Cohort' in ws.findtext('table/cols')
        assert root.xpath(f'//edit-parameter-action/source[@worksheet="{mode}"]')
    assert len(monthly) == 181
    assert '"Lost"' in root.xpath('//datasource[@name="Parameters"]/column/@value')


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
