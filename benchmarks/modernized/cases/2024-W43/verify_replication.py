"""Verify W43 package structure and independently aggregate its locked orders."""
from collections import defaultdict
import csv
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile

from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
START, END = date(2021, 1, 3), date(2024, 12, 30)
FIELDS = ('Customer Name', 'Manufacturer', 'Region', 'Order Date (Year)')
SETS = ('Selected Customers', 'Selected Manufacturers', 'Selected Regions', 'Selected Years')
TABLE = '"Extract"."Orders_ECFCA1FB690A41FE803BC071773BA862"'
LEVELS = ('[Customer Name]', '[Product Name (group)]', '[Region]', '[Order Date (Year)]')
USER = '{http://www.tableausoftware.com/xml/user}'
QUALIFIED = re.compile(r'(\[[^\]]+\])\.(\[[^\]]+\])')


def source_data():
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text('utf-8'))
    sources = {}
    for record in [*lock['extracted_data'], *lock['derived_data']]:
        path = HERE / record['file']
        content = path.read_bytes()
        assert (len(content), sha256(content).hexdigest()) == (record['bytes'], record['sha256']), path
        sources[path.suffix] = path
    with sources['.csv'].open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream)
        mapping = {row['Product Name']: row['Manufacturer'] for row in reader}
        assert reader.line_num - 1 == len(mapping) == 1871
    assert len(set(mapping.values())) == 173
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as runtime:
        with Connection(runtime.endpoint, str(sources['.hyper'])) as db:
            rows = db.execute_list_query(f'''SELECT "Sub-Category", "Region", "Customer Name", "Product Name",
                  CAST("Order Date" AS TEXT), CAST("Sales" AS NUMERIC(22, 6)) FROM {TABLE}''')
    assert len(rows) == 10194
    assert len(set(mapping) & {row[3] for row in rows}) == 1839
    return rows, mapping


def rollup(rows, mapping, *, regions=('East',), customers=(), manufacturers=(), years=(), start=START, end=END):
    base, filtered = defaultdict(Decimal), defaultdict(Decimal)
    for category, region, customer, product, date_text, sales in rows:
        base[category] += sales
        day = date.fromisoformat(date_text)
        manufacturer = mapping.get(product, product)
        if (start <= day <= end and (not regions or region in regions) and (not customers or customer in customers)
                and (not manufacturers or manufacturer in manufacturers) and (not years or day.year in years)):
            filtered[category] += sales
    details = {cat: (base[cat], filtered[cat], filtered[cat] / base[cat])
               for cat in sorted(base, key=base.__getitem__, reverse=True)}
    total, selected = sum(base.values()), sum(filtered.values())
    return (total, selected, selected / total), details


def verify_dependencies(tree):
    source, = tree.xpath('/workbook/datasources/datasource[connection]')
    source_id = source.get('name')
    columns = {node.get('name'): node for node in source.findall('column')}
    params = {node.get('name'): node for node in tree.xpath(
        '/workbook/datasources/datasource[@name="Parameters"]/column')}
    set_levels = dict(zip((f'[{name}]' for name in SETS), LEVELS, strict=True))
    sheets = {node.get('name'): node for node in tree.xpath('/workbook/worksheets/worksheet')}
    for name, sheet in sheets.items():
        view = sheet.find('table/view')
        assert set(view.xpath('datasources/datasource/@name')) == {source_id, 'Parameters'}, name
        local, = view.xpath('datasource-dependencies[@datasource=$name]', name=source_id)
        local_columns = {node.get('name'): node for node in local.findall('column')}
        instances = {node.get('name'): node for node in local.findall('column-instance')}
        assert len(local_columns) == len(local.findall('column')), name
        assert len(instances) == len(local.findall('column-instance')), name
        forbidden = {*set_levels, LEVELS[1], '[Manufacturer]'}
        invalid = sorted({node.get('column') for node in instances.values()} & forbidden)
        assert not invalid, (name, 'set or group bound as a worksheet instance', invalid)
        assert not set(local_columns) & set(set_levels), (name, 'worksheet columns shadow datasource sets')
        assert not local.findall('group'), name
        local_params = view.xpath('datasource-dependencies[@datasource="Parameters"]/column')
        assert all(dict(node.attrib) == dict(params[node.get('name')].attrib)
                   and node.get("source-field") == params[node.get("name")].get("source-field")
                   and node.get("default-value-field") == params[node.get("name")].get("default-value-field")
                   for node in local_params), name
        parameter_names = {node.get('name') for node in local_params}
        assert len(local_params) == len(params) == len(parameter_names) and parameter_names == params.keys(), name
        assert {*LEVELS, '[Product Name]', '[Order Date]'} <= local_columns.keys(), name
        for field, node in local_columns.items():
            definition = columns[field]
            assert all(node.get(key) == definition.get(key) for key in ('name', 'datatype', 'role', 'type')), (name, field)
            calc = node.find('calculation')
            if calc is None:
                assert definition.find('calculation') is None, (name, field)
                continue
            original = definition.find('calculation')
            assert dict(calc.attrib) == dict(original.attrib), (name, field)
            if calc.get('class') == 'categorical-bin':
                assert calc.get('column') in local_columns, (name, field, calc.get('column'))
                assert [(bin_.get('value'), [value.text for value in bin_]) for bin_ in calc] == [
                    (bin_.get('value'), [value.text for value in bin_]) for bin_ in original], name
            formula = calc.get('formula', '')
            assert all(scope == '[Parameters]' and parameter in parameter_names
                       for scope, parameter in QUALIFIED.findall(formula)), (name, field)
            formula = QUALIFIED.sub('', formula)
            for reference in re.findall(r'\[[^\]]+\]', formula):
                if reference in set_levels:
                    assert set_levels[reference] in local_columns, (name, field, reference)
                else:
                    assert reference in local_columns, (name, field, reference)
        for node in instances.values():
            assert node.get('column') in local_columns, (name, node.attrib)
            assert node.get('derivation') in {'Min', 'Sum', 'User', 'None'}, (name, node.attrib)
            assert node.get('derivation') != 'None' or node.get('column') == '[Sub-Category]', (name, node.attrib)
        assert instances['[usr:Selection Summary:nk]'].get('derivation') == 'User', name
        for node in sheet.xpath('.//*[not(ancestor-or-self::datasource-dependencies)]'):
            for value in (*node.attrib.values(), node.text or ''):
                for scope, reference in QUALIFIED.findall(value):
                    if scope == '[Parameters]':
                        assert reference in parameter_names, (name, scope, reference)
                    else:
                        assert scope == f'[{source_id}]', (name, scope)
                        assert reference in instances or reference in {'[:Measure Names]', '[Multiple Values]'}, (
                            name, node.tag, reference)

    groups = {node.get('name'): node for node in source.findall('group')}
    assert groups.keys() == set_levels.keys() and len(source.findall('group')) == len(set_levels)
    for name, level in set_levels.items():
        definition = groups[name]
        assert definition.get(f'{USER}ui-builder') == 'filter-group'
        member, = definition.findall('groupfilter')
        assert member.get('level') == level and level in columns
        instance, = source.xpath('column-instance[@column=$field]', field=name)
        assert (instance.get('name'), instance.get('derivation'), instance.get('type')) == (
            f'[io:{name[1:-1]}:nk]', 'InOut', 'nominal')
    dash, = tree.xpath('/workbook/dashboards/dashboard')
    controls = dash.xpath('zones//zone[@type-v2="setMembership"]')
    expected = [f'[{source_id}].{name}' for name in set_levels]
    assert [control.get('param') for control in controls] == expected
    assert {control.get('name') for control in controls} == {'Total Bar'}
    cards = tree.xpath('/workbook/windows/window[@class="worksheet"][@name="Total Bar"]'
                       '/cards/edge[@name="right"]/strip/card[@type="setMembership"]')
    assert [card.get('param') for card in cards] == expected
    assert all(card.get('mode') == 'checkdropdown' for card in cards)
    return {'worksheets': list(sheets), 'sets': len(groups), 'control_bindings': len(cards)}


def verify_structure(mapping):
    with ZipFile(OUTPUT) as package:
        assert set(package.namelist()) == {'replicated-workbook.twb', 'Sample - Superstore.hyper'}
        packaged = package.read('Sample - Superstore.hyper')
        assert packaged == (HERE / 'inputs/Sample - Superstore.hyper').read_bytes()
        tree = etree.fromstring(package.read('replicated-workbook.twb'), etree.XMLParser(resolve_entities=False, no_network=True))
    closure = verify_dependencies(tree)
    assert tree.xpath('//connection[@class="hyper"]/@dbname') == ['Sample - Superstore.hyper']
    assert set(tree.xpath('//relation[@type="table"]/@table')) == {'[Extract].[Orders_ECFCA1FB690A41FE803BC071773BA862]'}
    dash, = tree.xpath('/workbook/dashboards/dashboard')
    assert dash.get('name') == 'Total and Filtered Sales'
    size = dash.find('size')
    assert (size.get('minwidth'), size.get('maxwidth'), size.get('minheight'), size.get('maxheight')) == ('1000', '1000', '800', '800')
    assert tree.xpath('/workbook/windows/window[@class="dashboard"]/@name') == [dash.get('name')]
    rail = dash.xpath('./zones//zone[@type-v2="setMembership"]')
    assert tree.find('document-format-change-manifest/SetMembershipControl') is not None
    assert len(rail) == 4 and all(card.get('mode') == 'checkdropdown' and card.get('show-apply') == 'true' for card in rail)
    assert [card.get('param').split('.')[-1] for card in rail] == [f'[{name}]' for name in SETS]
    assert [card.findtext('formatted-text/run') for card in rail] == list(FIELDS)
    assert not dash.xpath('./zones//zone[@type-v2="filter"]')
    summary_zone, = dash.xpath('./zones//zone[@name="Filter values"]')
    assert int(summary_zone.get('y')) + int(summary_zone.get('h')) <= 100000
    assert int(summary_zone.get('h')) >= 20000
    assert dash.xpath('./zones//zone[@type-v2="paramctrl"]/@param') == ['[Parameters].[pStartDate]', '[Parameters].[pEndDate]']
    assert dash.xpath('./zones//zone[@type-v2="paramctrl"]/@mode') == ['slider', 'slider']
    parameters = tree.xpath('/workbook/datasources/datasource[@name="Parameters"]/column')
    assert [p.get('value') for p in parameters] == [f'#{START}#', f'#{END}#']
    ds, = tree.xpath('/workbook/datasources/datasource[@name!="Parameters"]')
    for p, agg in zip(parameters, ("MIN", "MAX"), strict=True):
        assert p.get("datatype") == "date" and not p.xpath("members|range")
        assert p.get("source-field") == f"[{ds.get('name')}].[Order Date]"
        assert p.get("default-value-field") == f"[{ds.get('name')}].[{agg} Order Date]"
        field = ds.find(f"column[@name='[{agg} Order Date]']/calculation")
        assert field.get("formula") == f"{{ FIXED : {agg}([Order Date]) }}"
    columns = {c.get('name'): c for c in tree.xpath('/workbook/datasources/datasource[connection]/column')}
    manufacturer = columns[LEVELS[1]]
    assert manufacturer.get('caption') == 'Manufacturer'
    group = manufacturer.find('calculation')
    assert (group.get('class'), group.get('column'), group.get('default')) == ('categorical-bin', '[Product Name]', None)
    def unquote(value):
        return re.sub(r'\\([\\"#%])', r'\1', value[1:-1])
    assert {unquote(value.text): unquote(bin_.get('value')) for bin_ in group for value in bin_} == mapping
    for name, formula in {'[All Store Sales]': '{ FIXED : SUM([Sales]) }',
                          '[Sales per Sub Cat]': '{ FIXED [Sub-Category] : SUM([Sales]) }',
                          '[% Total]': 'SUM([Filtered Sales]) / MIN([Sales per Sub Cat])',
                          '[% of Store Sales]': 'SUM([Filtered Sales]) / MIN([All Store Sales])',
                          '[Order Date (Year)]': 'YEAR([Order Date])',
                          '[Filtered Sales]': 'IF [Selected Customers] AND [Selected Manufacturers] AND [Selected Regions] AND [Selected Years] AND [Filter - Order Date] THEN [Sales] ELSE 0 END',
                          '[Filter - Order Date]': '[Order Date] >= [Parameters].[pStartDate] AND [Order Date] <= [Parameters].[pEndDate]'}.items():
        assert columns[name].find('calculation').get('formula') == formula, name
    sheets = {sheet.get('name'): sheet for sheet in tree.xpath('/workbook/worksheets/worksheet')}
    assert set(sheets) == {'Total Bar', 'Sub Cats', 'Filter values', 'Data', 'Total Data'}
    for level, selection in zip(LEVELS, SETS, strict=True):
        member, = tree.xpath(f'/workbook/datasources/datasource[connection]/group[@name="[{selection}]"]/groupfilter')
        assert member.get('level') == level
        assert (member.get('function'), member.get('member')) == (
            ('member', '"East"') if level == '[Region]' else ('level-members', None))
    for name, sheet in sheets.items():
        tooltip = sheet.xpath('table/panes/pane/encodings/tooltip/@column')
        assert all(ref.split('.')[-1].startswith('[usr:') for ref in tooltip), (name, tooltip)
        assert sum(ref.endswith('[usr:Selection Summary:nk]') for ref in tooltip) == (name != 'Filter values'), name
        assert not sheet.xpath('table/view/filter[not(contains(@column,"Measure Names"))]'), name
    for name, baseline in [('Total Bar', 'All Store Sales'), ('Sub Cats', 'Sales per Sub Cat')]:
        sheet = sheets[name]
        assert sheet.xpath('table/panes/pane/mark/@class') == ['Bar'] * 2
        assert sheet.xpath('table/panes/pane/style/style-rule/format[@attr="mark-color"]/@value') == ['#d9d9d9', '#85a4d2']
        assert sheet.xpath('table/panes/pane/style/style-rule/format[@attr="size"]/@value') == ['1', '0.46']
        axis, = sheet.xpath('table/style/style-rule/encoding[@fold="true" and @synchronized="true"]')
        assert axis.get('scope') == 'cols' and ':Filtered Sales:qk]' in axis.get('field')
        assert f':{baseline}:qk]' in sheet.findtext('table/cols')
        assert len(sheet.xpath('.//customized-tooltip//run[contains(text(),"Proportion of Total")]')) == 2
    sort, = sheets['Sub Cats'].xpath('table/view/computed-sort')
    assert sort.get('direction') == 'DESC' and 'Sales per Sub Cat' in sort.get('using')
    for name in ('Data', 'Total Data'):
        assert len(sheets[name].xpath('table/view/filter[contains(@column,"Measure Names")]//groupfilter[@function="member"]')) == 3
    summary = ' '.join(sheets['Filter values'].xpath('layout-options/title//run/text()'))
    assert all(field in summary for field in ('pStartDate', 'pEndDate'))
    assert sheets['Filter values'].xpath('table/panes/pane/encodings/text[contains(@column,"Selection Summary")]')
    selection_summary = columns['[Selection Summary]'].find('calculation').get('formula')
    assert all(f'[{selection}]' in selection_summary for selection in SETS)
    assert all(value in selection_summary for value in ('"All"', '"None"', '" selected"'))
    assert columns['[Selection Summary]'].get('role') == 'dimension'
    for selection, level in zip(SETS, LEVELS, strict=True):
        assert f'COUNTD(IF [{selection}] THEN {level} END)' in selection_summary
    return closure


def verify_author_csv(categories):
    path = HERE / 'evidence/cloud-author-dd22a702f0d7/sheet-1.csv'
    receipt = json.loads(path.with_name('receipt.json').read_text('utf-8'))
    table = receipt['tables']['sheet-1']
    assert receipt['role'] == 'author' and receipt['sha256'] == (
        'dd22a702f0d724e7d698641b15cf5d97a9d92f6151719f5877401da273f4eb89')
    assert sha256(path.read_bytes()).hexdigest() == table['sha256'] and table['name'] == 'Data'
    columns = {'Sales per Sub Cat': 0, 'Sales': 1, '% Total': 2}
    seen = set()
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        assert next(reader) == table['columns']
        for category, measure, value in reader:
            key = (category, measure)
            assert key not in seen, key
            seen.add(key)
            tolerance = Decimal('0.0000000005' if measure == '% Total' else '0.00000001')
            assert abs(Decimal(value.replace(',', '')) - categories[category][columns[measure]]) <= tolerance, key
    assert seen == {(category, measure) for category in categories for measure in columns}
    return len(seen)


def main():
    rows, mapping = source_data()
    dates = [date.fromisoformat(row[4]) for row in rows]
    assert (min(dates), max(dates)) == (START, END)
    default, categories = rollup(rows, mapping)
    assert len(categories) == 17 and all(filtered > 0 for _, filtered, _ in categories.values())
    assert categories['Chairs'][:2] == (Decimal('335768.249'), Decimal('97515.683'))
    reset, reset_subcats = rollup(rows, mapping, regions=())
    assert reset[2] == 1 and all(values[2] == 1 for values in reset_subcats.values())
    assert default[0] == reset[0] and default[1] < reset[1]
    first_day, first_subcats = rollup(rows, mapping, regions=(), start=START, end=START)
    last_day, _ = rollup(rows, mapping, regions=(), start=END, end=END)
    assert 0 < first_day[1] < first_day[0] and 0 < last_day[1] < last_day[0]
    sample = rows[0]
    intersect, intersect_subcats = rollup(rows, mapping, regions=(sample[1],), customers=(sample[2],),
                          manufacturers=(mapping.get(sample[3], sample[3]),), years=(2021,))
    assert 0 < intersect[1] < default[1] and intersect[0] == default[0]
    empty, empty_subcats = rollup(rows, mapping, regions=(), start=END, end=START)
    for scenario in (reset_subcats, first_subcats, intersect_subcats, empty_subcats):
        assert {name: values[0] for name, values in scenario.items()} == {name: values[0] for name, values in categories.items()}
    assert any(filtered == 0 for _, filtered, _ in first_subcats.values())
    assert empty == (default[0], Decimal(0), Decimal(0))
    assert all(filtered == ratio == 0 for _, filtered, ratio in empty_subcats.values())
    closure = verify_structure(mapping)
    author_observations = verify_author_csv(categories)
    print(json.dumps({'sha256': sha256(OUTPUT.read_bytes()).hexdigest(),
        'acceptance': {'locked-default-data': 'pass', 'native-structure': 'pass'},
        'dependency_closure': closure, 'author_default_csv_observations': author_observations,
        'orders': len(rows), 'subcategories': len(categories), 'manufacturers': len(set(mapping.values())),
        'default': list(map(str, default)), 'reset': list(map(str, reset)),
        'first_day_filtered': str(first_day[1]), 'last_day_filtered': str(last_day[1]),
        'combined_selection_filtered': str(intersect[1]),
        'one_day_zero_subcategories': sum(value[1] == 0 for value in first_subcats.values()),
        'empty_intersection': {'total': empty, 'retained_subcategories': len(empty_subcats)}, 'detail': categories}, default=str, indent=2))


if __name__ == '__main__':
    main()
