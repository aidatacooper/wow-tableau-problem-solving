"""Verify package structure and independently calculate expected monthly values."""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
OUTPUT = CASE / "outputs/replicated-workbook.twbx"
FORMULAS = {
    "Running Total": "SUM([Sales]) + PREVIOUS_VALUE(0)",
    "3 Month Moving Average": "WINDOW_AVG(SUM([Sales]), -2, 0)",
}
YEARS = range(2021, 2025)


def expected_months():
    lock = json.loads((CASE / "inputs/source-lock.json").read_bytes())
    item, = lock["extracted_data"]
    data = CASE / item["file"]
    assert len(data.read_bytes()) == item["bytes"]
    assert sha256(data.read_bytes()).hexdigest() == item["sha256"]
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as hyper:
        with Connection(hyper.endpoint, data) as connection:
            raw = connection.execute_list_query('''
                SELECT DATE_TRUNC('month', "Order Date"), SUM(CAST("Sales" AS NUMERIC(18, 6))), COUNT(*)
                FROM "Extract"."Extract" GROUP BY 1 ORDER BY 1
            ''')
            row_count, = connection.execute_list_query('SELECT COUNT(*) FROM "Extract"."Extract"')[0]
            year_starts = connection.execute_list_query('''
                SELECT EXTRACT(YEAR FROM "Order Date"), MIN(DATE_TRUNC('year', "Order Date"))
                FROM "Extract"."Extract" GROUP BY 1 ORDER BY 1
            ''')
    assert sum(row[2] for row in raw) == row_count and row_count == 10194
    assert [(int(year), date.year, date.month, date.day) for year, date in year_starts] == [
        (year, year, 1, 1) for year in YEARS
    ]
    assert [(month.year, month.month) for month, _, _ in raw] == [
        (year, month) for year in range(2021, 2025) for month in range(1, 13)
    ]
    sales = [Decimal(str(total)) for _, total, _ in raw]
    expected = {}
    for index, (month, _, _) in enumerate(raw):
        window = sales[max(0, index - 2):index + 1]
        expected[f"{month.year:04}-{month.month:02}"] = {
            "Sales": str(sales[index]),
            "Running Total": str(sum(sales[:index + 1])),
            "3 Month Moving Average": str(sum(window) / len(window)),
        }
    return {"input_sha256": item["sha256"], "orders": row_count, "months": expected,
            "year_starts": [f"{year}-01-01" for year in YEARS]}


def verify_year_markers(viz, year_starts):
    shared, = viz.xpath('panes/pane[not(@id) and not(@y-axis-name)]')
    assert shared is viz.find('panes/pane')
    lines = viz.xpath('panes/pane/reference-line')
    assert [line.get('label') for line in lines] == [str(year) for year in YEARS]
    assert lines == shared.findall('reference-line')
    assert not viz.xpath('panes/pane/encodings/lod')
    for index, (start, line) in enumerate(zip(year_starts, lines, strict=True)):
        assert line.get('value') == f'#{start} 00:00:00#'
        assert line.get('axis-column') == line.get('value-column') == viz.findtext('cols')
        assert (line.get('formula'), line.get('scope'), line.get('label-type'), line.get('z-order')) == (
            'constant', 'per-pane', 'custom', str(index + 1))
        line_id = f"refline{index}"
        assert line.get('id') == line_id
        formats = dict((x.get('attr'), x.get('value')) for x in viz.xpath(
            'style/style-rule[@element="refline"]/format[@id=$id]', id=line_id))
        assert all(formats.get(key) == value for key, value in {
            'line-pattern-only': 'dashed', 'stroke-color': '#ffffff', 'line-visibility': 'on',
            'vertical-align': 'top', 'text-align': 'right',
        }.items())


def verify():
    lock = json.loads((CASE / "inputs/source-lock.json").read_bytes())
    data, = lock["extracted_data"]
    with ZipFile(OUTPUT) as package:
        twb, = [name for name in package.namelist() if name.endswith(".twb")]
        hyper, = [name for name in package.namelist() if name.endswith(".hyper")]
        assert len(package.namelist()) == 2 and twb
        assert sha256(package.read(hyper)).hexdigest() == data["sha256"]  # input
    root = load_workbook_root(OUTPUT)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    assert root.xpath('//connection[@class="hyper"][@dbname=$name]', name=hyper)
    sources = root.xpath('datasources/datasource/column[calculation]')
    calculations = {item.get('caption'): item for item in sources}
    assert set(calculations) == FORMULAS.keys()
    assert len(sources) == 2
    assert {name: calculations[name].find('calculation').get('formula') for name in FORMULAS} == FORMULAS
    assert not root.xpath('actions/*|datasources/datasource[@name="Parameters"]')
    fields = {calculations[name].get('name') for name in FORMULAS}
    viz, = root.xpath('worksheets/worksheet[@name="Viz"]/table')
    data_table, = root.xpath('worksheets/worksheet[@name="Data"]/table')
    for table, ordering in ((viz, "Rows"), (data_table, "Columns")):
        instances = [item for item in table.xpath('view/datasource-dependencies/column-instance') if item.get('column') in fields]
        assert len(instances) == 2 and {item.get('column') for item in instances} == fields
        assert all(item.find('table-calc').get('ordering-type') == ordering for item in instances)  # calcs
    assert not viz.xpath('view/filter')
    assert data_table.findtext('rows').endswith('.[tmn:Order Date:ok]')
    assert data_table.findtext('cols').endswith('.[:Measure Names]')
    assert len(data_table.xpath('view/filter/groupfilter/groupfilter[@function="member"]')) == 3
    month_axis = viz.findtext('cols')
    assert month_axis.endswith('.[tmn:Order Date:qk]')
    expected = expected_months()
    verify_year_markers(viz, expected['year_starts'])
    assert not data_table.xpath('.//reference-line')
    panes = viz.xpath('panes/pane[@id]')
    assert [pane.find('mark').get('class') for pane in panes] == ["Area", "Area", "Line", "Line"]
    axes = [pane.get('y-axis-name') for pane in panes]
    assert axes[:2] == axes[2:] and len(set(axes)) == 2
    assert [pane.get('y-index') for pane in panes] == [None, None, '1', '1']
    for index, pane in enumerate(panes):
        style = {item.get('attr'): item.get('value') for item in pane.xpath('style/style-rule[@element="mark"]/format')}
        assert style['mark-color'] == ('#a16eaf', '#67c79c')[index % 2]
        assert style['mark-transparency'] == ('65' if index < 2 else '255')
        runs = pane.xpath('customized-tooltip/formatted-text/run/text()')
        assert sum('Order Date:' in run for run in runs) == 1
        assert all(f'<{axis}>' in runs for axis in axes[:2])
        assert 'Running Total:' in ''.join(runs) and '3 Month Moving Average:' in ''.join(runs)
    styles = viz.xpath('style/style-rule[@element="axis"]/encoding')
    assert {item.get('field') for item in styles if item.get('synchronized') == 'true' and item.get('fold') == 'true'} == set(axes)
    dates, = (item for item in styles if item.get('field') == month_axis)
    assert (dates.get('min'), dates.get('max'), dates.get('major-units')) == (
        '#2021-01-01 00:00:00#', '#2024-12-31 00:00:00#', 'months')
    dashboard, = root.xpath('dashboards/dashboard')
    size = dashboard.find('size')
    assert (size.get('maxwidth'), size.get('maxheight')) == ('1000', '700')
    assert dashboard.xpath('zones//zone[@name]/@name') == ['Viz']  # dashboard
    assert len(dashboard.xpath('zones//zone')) == 8
    assert dashboard.xpath('.//run[@hyperlink]/text()') == ['https://workout-wednesday.com/2025w1tab/']
    assert root.xpath('windows/window[@class="dashboard"][@maximized="true"]/@name') == [dashboard.get('name')]
    return expected


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected', type=Path)
    options = parser.parse_args()
    reference = verify()
    reference['workbook_sha256'] = sha256(OUTPUT.read_bytes()).hexdigest()
    if options.expected:
        options.expected.write_text(json.dumps(reference, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f"PASS input/calcs/dashboard/year markers (static), {reference['orders']} rows, "
          f"{len(reference['months'])} months and {len(reference['year_starts'])} year starts, "
          f"{reference['workbook_sha256']}")
