"""Check source-reconciliation and native-workbook against the locked transactions."""

from collections import defaultdict
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DEFAULT = '2021-07'


def reference(case=HERE):
    source, = json.loads((case / 'inputs/source-lock.json').read_text(encoding='utf-8'))['extracted_data']
    original = case / source['file']
    assert sha256(original.read_bytes()).hexdigest() == source['sha256']
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, original) as db:
            transactions = db.execute_list_query('SELECT "Order Date", "State/Province", "Sales" FROM "Extract"."Extract"')
    assert len(transactions) == 10194
    total = defaultdict(Decimal)
    states = set()
    months = set()
    for order_date, state, sales in transactions:
        month = str(order_date)[:7]
        # The original Hyper uses IEEE double and carries sub-micro-dollar artifacts.
        total[month, state] += Decimal(str(sales)).quantize(Decimal('0.000001'))
        months.add(month)
        states.add(state)
    assert (len(months), len(states), min(months), max(months)) == (48, 59, '2020-01', '2023-12')
    expected = {}
    for month in months:
        year, number = map(int, month.split('-'))
        previous_key = f'{year - 1}-12' if number == 1 else f'{year}-{number - 1:02}'
        values = {state: (total[month, state], total[previous_key, state]) for state in states}
        deltas = {state: current - previous for state, (current, previous) in values.items()}
        for state, (current, previous) in values.items():
            key = (deltas[state], state)
            lower = sum((delta, other) < key for other, delta in deltas.items())
            higher = sum((delta, other) > key for other, delta in deltas.items())
            expected[month, state] = (current, previous, deltas[state], lower + 1, higher + 1)
    return expected


def selection(expected, month, n):
    return {state: values for (when, state), values in expected.items() if when == month and min(values[3:]) <= n}


def check_packaged_data(expected):
    with TemporaryDirectory(dir=OUTPUT.parent) as stage:
        packaged = Path(stage) / 'variance.hyper'
        with ZipFile(OUTPUT) as package:
            assert package.testzip() is None
            extract_name, = [name for name in package.namelist() if name.endswith('.hyper')]
            packaged.write_bytes(package.read(extract_name))
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
            with Connection(process.endpoint, packaged) as db:
                rows = db.execute_list_query('''
                    SELECT "Month Key", "State/Province", "Selected Month Sales", "Previous Month Sales",
                           "Difference in Sales", "Asc", "Desc" FROM "Extract"."Extract"
                ''')
    observed = {(str(month)[:7], state): tuple(record) for month, state, *record in rows}
    assert len(observed) == len(rows) == len(expected) == 2832
    assert observed.keys() == expected.keys()
    for key, record in expected.items():
        assert observed[key] == record, (key, record, observed[key])


def check_native(months):
    root = load_workbook_root(OUTPUT)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema
    assert schema.valid or schema.compatibility_warnings, schema
    assert not root.xpath('./datasources/datasource/group')
    parameters = root.xpath('./datasources/datasource[@name="Parameters"]/column')
    assert [(p.get('caption'), p.get('value'), p.get('datatype')) for p in parameters] == [
        ('Select Date', '#2021-07-01#', 'date'), ('Top States', '12', 'integer')]
    ds, = root.xpath('./datasources/datasource[@name!="Parameters"]')
    assert parameters[0].get("source-field") == f"[{ds.get('name')}].[Month Key]"
    assert not parameters[0].xpath("members|range")
    assert "2021-07" in months and len(months) == 48
    fields = {c.get('caption'): c.find('calculation').get('formula')
              for c in root.xpath('./datasources/datasource[@name!="Parameters"]/column[calculation]')}
    assert fields['Show Date'] == '[Month Key] = [Parameters].[Parameter 1]'
    assert fields['Show Rank'] == '[Asc] <= [Parameters].[Parameter 2] OR [Desc] <= [Parameters].[Parameter 2]'
    assert fields['Change Direction'] == 'IF [Difference in Sales] > 0 THEN "Increase" ELSE "No increase" END'
    assert all('{' not in formula for formula in fields.values())
    for name, mark in [('Variance by State', 'Bar'), ('Variance Rank Detail', 'Text')]:
        table, = root.xpath(f'./worksheets/worksheet[@name="{name}"]/table')
        assert ':State/Province:nk]' in table.findtext('rows')
        assert table.xpath('./panes/pane/mark/@class') == [mark]
        assert {field for f in table.xpath('./view/filter[groupfilter/@member="true"]/@column')
                for field in ('Show Date', 'Show Rank') if f':{field}:nk]' in f} == {'Show Date', 'Show Rank'}
        rank_sort, = table.xpath('./view/shelf-sorts/shelf-sort-v2')
        assert rank_sort.get('direction') == 'DESC' and ':Desc:qk]' in rank_sort.get('measure-to-sort-by')
        if mark == 'Bar':
            assert ':Selected Month:nk]' in table.findtext('cols') and ':Difference in Sales:qk]' in table.findtext('cols')
            tooltip = ''.join(table.xpath('./panes/pane/customized-tooltip/formatted-text/run/text()'))
            assert all(name in tooltip for name in ('State/Province', 'Selected Month Sales', 'Difference in Sales'))
            assert sum(len(table.xpath(f'./panes/pane/encodings/{channel}')) for channel in ('color', 'tooltip')) == 2
        else:
            assert 'Measure Names' in table.findtext('cols')
            assert all(any(f':{field}:' in item for item in table.xpath('./view/filter//groupfilter/@member'))
                       for field in ('Exact Variance', 'Exact Selected Sales', 'Exact Previous Sales', 'Asc', 'Desc'))
    dash, = root.xpath('./dashboards/dashboard[@name="Top and Bottom Variance"]')
    assert all(dash.find('size').get(key) == '800' for key in ('minwidth', 'maxwidth', 'minheight', 'maxheight'))
    assert [(zone.get('mode'), zone.get('param')) for zone in dash.xpath('.//zone[@type-v2="paramctrl"]')] == [
        ('compact', '[Parameters].[Parameter 1]'), ('type_in', '[Parameters].[Parameter 2]')]
    assert len(dash.xpath('.//zone[@name="Variance by State"]')) == 1
    return asdict(schema)


def verify():
    expected = reference()
    check_packaged_data(expected)
    schema = check_native({month for month, _ in expected})
    visible = selection(expected, DEFAULT, 12)
    assert len(visible) == 24 and sum(row[2] > 0 for row in visible.values()) == 12
    assert set(selection(expected, DEFAULT, 1)) == {'Florida', 'Illinois'}
    assert visible['Florida'] == (Decimal('259.424'), Decimal('4467.936'), Decimal('-4208.512'), 1, 59)
    assert visible['Illinois'][2:] == (Decimal('3564.118'), 59, 1)
    assert visible['Colorado'][0] == 0 and visible['Colorado'][3] == 12
    assert visible['Arizona'][4] == 12 and visible['Arizona'][2] == Decimal('300.260')
    assert not selection(expected, DEFAULT, 0)
    assert len(selection(expected, DEFAULT, 29)) == 58 and len(selection(expected, DEFAULT, 30)) == 59
    assert len(selection(expected, DEFAULT, 59)) == 59 and len(selection(expected, DEFAULT, 70)) == 59
    assert all(v[1] == 0 for (month, _), v in expected.items() if month == '2020-01')
    assert any(v[2] != 0 for v in selection(expected, '2023-12', 12).values())
    return {'sha256': sha256(OUTPUT.read_bytes()).hexdigest(), 'schema': schema, 'transactions': 10194,
            'state_month_rows': len(expected), 'default_month': DEFAULT, 'default_n': 12, 'visible_states': len(visible),
            'default_selected_sales_sum': str(sum(value[0] for value in visible.values())),
            'default_previous_sales_sum': str(sum(value[1] for value in visible.values())),
            'default_change_sum': str(sum(value[2] for value in visible.values())),
            'edge_cases': {'n1': sorted(selection(expected, DEFAULT, 1)), 'n0': 0, 'n29': 58, 'n30': 59,
                           'earliest_month_prior_sales': 0, 'latest_month': '2023-12'},
            'visible_values': {state: list(map(str, row)) for state, row in sorted(visible.items(), key=lambda item: item[1][3])}}


if __name__ == '__main__':
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
