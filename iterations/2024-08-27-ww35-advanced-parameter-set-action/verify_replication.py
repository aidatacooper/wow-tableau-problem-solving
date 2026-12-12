"""Verify the package structurally and independently aggregate the locked raw orders."""
from collections import defaultdict
from hashlib import sha256
import json
from math import fsum, isclose
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
DASHBOARD = 'WOW2024 W35'
SHEET = 'Sub-Category Sales'
DEFAULT_YEAR = '2024'
DEFAULT_SELECTION = 'Furnishings'
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'


def verify(package=OUTPUT):
    lock = json.loads((HERE / 'inputs/source-lock.json').read_bytes())
    original, = lock['extracted_data']
    derived, = lock['derived_data']
    assert derived['derived_from'] == original['file']
    # locked-data
    for item in (original, derived):
        payload = (HERE / item['file']).read_bytes()
        assert len(payload) == item['bytes'] and sha256(payload).hexdigest() == item['sha256'], item['file']
    with ZipFile(package) as archive:
        twb, = [name for name in archive.namelist() if name.endswith('.twb')]
        extract, = [name for name in archive.namelist() if name.endswith('.hyper')]
        assert sha256(archive.read(extract)).hexdigest() == derived['sha256']
        book = ET.fromstring(archive.read(twb))
    connection, = book.findall('.//named-connection/connection[@class="hyper"]')
    assert connection.get('dbname').replace('\\', '/') == extract

    buckets = defaultdict(list)
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as process:
        with Connection(process.endpoint, HERE / original['file']) as source:
            query = 'SELECT "Order Date", "Sub-Category", "Sales" FROM "Extract"."Extract"'
            for date, category, sales in source.execute_list_query(query):
                assert date is not None and category and sales is not None
                buckets[str(date.year), category].append(sales)
        with Connection(process.endpoint, HERE / derived['file']) as scaffold:
            modeled = scaffold.execute_list_query('SELECT "Year", "Sub-Category", "Sales", "Row Section" FROM "Extract"."Extract"')
    # yearly-sales
    totals = {key: fsum(values) for key, values in buckets.items()}
    assert sum(map(len, buckets.values())) == 10194
    assert set(year for year, _ in totals) == {'2021', '2022', '2023', '2024'}
    assert len(totals) == 4 * 17
    actual = {(year, category, section): value for year, category, value, section in modeled}
    assert len(actual) == len(modeled) == 2 * len(totals)
    for (year, category), total in totals.items():
        for section in ('0', '1'):
            assert isclose(actual[year, category, section], total, rel_tol=0, abs_tol=1e-8), (year, category, section)

    dash, = book.findall('./dashboards/dashboard')
    sheet, = book.findall('./worksheets/worksheet')
    assert (dash.get('name'), sheet.get('name')) == (DASHBOARD, SHEET)
    size = dash.find('size')
    assert all(size.get(key) == value for key, value in
               {'minwidth': '900', 'maxwidth': '900', 'minheight': '700', 'maxheight': '700'}.items())
    layout = dash.find('zones')
    filter_card, = layout.findall('.//zone[@type-v2="filter"]')
    plot = layout.find(f'.//zone[@name="{SHEET}"][@show-title="false"]')
    assert plot is not None
    assert filter_card.get('mode') == 'dropdown' and filter_card.get('show-all') == 'false'
    view = sheet.find('./table/view')
    filters = {node.get('column'): node for node in view.findall('./filter')}
    year_ref = filter_card.get('param')
    assert year_ref.endswith('.[none:Year:nk]')
    assert filters[year_ref].find('groupfilter').get('member') == '"2024"'

    # default-model and native-controls
    fields = {n.get('caption'): n for n in book.findall('./datasources/datasource/column') if n.get('caption')}
    formulas = {key: fields[key].find('calculation').get('formula') for key in ('Visible Row', 'Row Label', 'Highlight')}
    ds = book.find('./datasources/datasource/group/..')
    selection, = ds.findall('./group')
    selected = selection.get('name')
    member = selection.find('groupfilter')
    assert member.get('level') == '[Sub-Category]' and member.get('member') == '"Furnishings"'
    assert formulas['Visible Row'] == f'[Row Section] = "1" OR {selected}'
    assert formulas['Highlight'] == f'IF {selected} THEN "Selected" ELSE "Other" END'
    assert formulas['Row Label'] == f'IF {selected} THEN "●  " ELSE "○  " END + [Sub-Category]'
    ds_ref = f"[{ds.get('name')}]"
    mask_ref = f'{ds_ref}.[none:{fields["Visible Row"].get("name")[1:-1]}:nk]'
    assert filters[mask_ref].find('groupfilter').get('member') == 'true'
    action, = book.findall('./actions/edit-group-action')
    assert action.find('activation').get('type') == 'on-select'
    assert action.find('source').attrib == {'dashboard': DASHBOARD, 'type': 'sheet', 'worksheet': SHEET}
    assert action.find('single-select').get('value') == 'true'
    assert {n.get('name'): n.get('value') for n in action.findall('./params/param')} == {
        'target-group': f'{ds_ref}.{selected}', 'selection-clear-set-option': 'keep-members',
        'add-or-remove-marks': 'assign',
    }
    rows = sheet.find('./table/rows').text
    row_label = fields['Row Label'].get('name')[1:-1]
    assert rows.index('[none:Row Section:nk]') < rows.index(f'[none:{row_label}:nk]')
    sales = f'{ds_ref}.[sum:Sales:qk]'
    row_label_ref = f'{ds_ref}.[none:{row_label}:nk]'
    sorter, = view.findall('./shelf-sorts/shelf-sort-v2')
    assert sorter.get('direction') == 'DESC' and sorter.get('measure-to-sort-by') == sales
    assert sorter.get('dimension-to-sort') == row_label_ref
    axis, = sheet.findall('.//style-rule[@element="axis"]/encoding[@range-type="fixed"]')
    assert axis.get('field') == sales and float(axis.get('min')) == 0
    assert float(axis.get('max')) >= max(totals.values())
    assert sheet.find('./table/panes/pane/mark').get('class') == 'Bar'
    assert sheet.find('./table/panes/pane/encodings/text').get('column') == sales
    assert sheet.find('./table/panes/pane/encodings/lod').get('column').endswith('.[none:Sub-Category:nk]')

    # display-labels
    header, = sheet.findall('./table/style/style-rule[@element="header"]/format[@attr="width"]')
    assert header.attrib == {'attr': 'width', 'field': row_label_ref, 'value': '184'}
    sales_column = view.find('./datasource-dependencies/column[@name="[Sales]"]')
    assert sales_column.get('default-format') == 'n#,##0;-#,##0'
    label = sheet.find('./table/panes/pane/customized-label/formatted-text')
    assert ''.join(run.text or '' for run in label) == f'$<{sales}>'

    expected = {year: dict(sorted(((category, value) for (y, category), value in totals.items() if y == year),
                                  key=lambda item: (-item[1], item[0]))) for year in sorted({y for y, _ in totals})}
    ranking = expected[DEFAULT_YEAR]
    assert isclose(ranking[DEFAULT_SELECTION], 29927.276, abs_tol=1e-8)
    assert next(iter(ranking)) == 'Phones' and isclose(ranking['Phones'], 105668.392, abs_tol=1e-8)
    return {'twbx_sha256': sha256(package.read_bytes()).hexdigest(), 'locked_order_rows': 10194,
            'display_rows': len(modeled), 'year_totals': expected,
            'default_year': DEFAULT_YEAR, 'default_selection': DEFAULT_SELECTION,
            'default_display_order': [DEFAULT_SELECTION, *ranking]}


if __name__ == '__main__':
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
