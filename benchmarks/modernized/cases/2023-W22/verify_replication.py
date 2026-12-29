"""Verify the final package and independently recompute W22 business results."""

import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from importlib.metadata import distribution, version
from math import fsum, isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cwtwb
from cwtwb import TWBEditor
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASHBOARD = '2023_05_31_WW22_Filter_Highlight'
GRAINS = ('Month', 'Quarter', 'Week')
KPIS = ('Sales', 'Profit', 'Profit Ratio', 'Orders')
LOWER, UPPER = date(2023, 1, 1), date(2026, 12, 31)
DATE, SALES, PROFIT, ORDER = range(4)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_orders(hyper, path):
    with Connection(hyper.endpoint, path) as db:
        table, = [table for schema in db.catalog.get_schema_names() for table in db.catalog.get_table_names(schema)]
        records = db.execute_list_query(f'''SELECT CAST("Order Date" AS TEXT), "Sales", "Profit", "Order ID"
                                             FROM {table}''')
    return [(date.fromisoformat(day), sales, profit, order) for day, sales, profit, order in records]


def metrics(rows):
    sales = fsum(row[SALES] for row in rows) if rows else None
    profit = fsum(row[PROFIT] for row in rows) if rows else None
    return {'rows': len(rows), 'sales': sales, 'profit': profit,
            'profit_ratio': profit / sales if sales else None,
            'orders': len({row[ORDER] for row in rows if row[ORDER] is not None})}


def buckets(rows, grain):
    groups = defaultdict(list)
    for row in rows:
        day = row[DATE]
        if grain == 'Month':
            key = day.replace(day=1)
        elif grain == 'Quarter':
            key = day.replace(month=3*((day.month-1)//3)+1, day=1)
        elif grain == 'Week':
            key = day - timedelta(days=(day.weekday()+1) % 7)
        else:
            raise ValueError(grain)
        groups[key].append(row)
    return {key.isoformat(): metrics(groups[key]) for key in sorted(groups)}


def business(rows):
    # acceptance: locked-data-and-metrics
    default = [row for row in rows if LOWER <= row[DATE] <= UPPER]
    result = metrics(default)
    assert len(rows) == 10194 and len(default) == 3379
    assert result['orders'] == 1723 and isclose(result['sales'], 745567.5312, abs_tol=1e-7)
    assert isclose(result['profit'], 95926.3476, abs_tol=1e-7)
    assert isclose(result['profit_ratio'], 0.12866218496077125, abs_tol=1e-12)
    month, quarter, week = [buckets(default, grain) for grain in GRAINS]
    assert (len(month), len(quarter), len(week)) == (12, 4, 52)
    assert max(month, key=lambda k: month[k]['profit']) == '2023-03-01'
    assert min(month, key=lambda k: month[k]['profit']) == '2023-04-01'
    for groups in (month, quarter, week):
        assert sum(point['rows'] for point in groups.values()) == len(default)
        assert isclose(fsum(point['profit'] for point in groups.values()), result['profit'], abs_tol=1e-7)
    partial = [row for row in default if date(2023, 3, 15) <= row[DATE] <= date(2023, 4, 2)]
    partial_month = buckets(partial, 'Month')
    assert set(partial_month) == {'2023-03-01', '2023-04-01'}
    assert partial_month['2023-03-01']['orders'] < month['2023-03-01']['orders']
    full = metrics(rows)
    assert full['orders'] == 5111
    assert date(2020, 1, 3) == min(row[DATE] for row in rows)
    assert date(2023, 12, 30) == max(row[DATE] for row in rows)
    assert metrics([]) == {'rows': 0, 'sales': None, 'profit': None, 'profit_ratio': None, 'orders': 0}
    return {'all_data': full, 'default_totals': result, 'default_months': month,
            'default_quarters': quarter, 'default_week_count': len(week),
            'selected_week_2023_01_01': week['2023-01-01'], 'selected_month_2023_03': month['2023-03-01'],
            'selected_quarter_2023_q2': quarter['2023-04-01'], 'no_highlight': metrics([]),
            'partial_range_2023_03_15_to_04_02': {'total': metrics(partial), 'months': partial_month}}


def verify_structure(root, entries):
    # acceptance: workbook-structure
    dashboards = root.xpath('./dashboards/dashboard/@name')
    assert dashboards == [DASHBOARD]
    assert root.xpath('./windows/window[@class="dashboard" and @maximized="true"]/@name') == dashboards
    connection, = root.xpath('./datasources/datasource//connection[@class="hyper"]')
    assert connection.get('dbname') in entries and not Path(connection.get('dbname')).is_absolute()
    assert connection.get('schema') == connection.get('tablename') == 'Extract'
    parameter_columns = root.xpath('./datasources/datasource[@name="Parameters"]/column')
    params = {column.get('caption'): column.get('value') for column in parameter_columns}
    assert params == {'Date Granularity': '"Monthly"', 'Selected Metric': '"PROFIT"'}
    sheets = {n.get('name'): n for n in root.xpath('./worksheets/worksheet')}
    assert set(sheets) == {*(f'{kpi} KPI' for kpi in KPIS), *(f'{grain} Chart' for grain in GRAINS), 'KPI Summary'}
    for sheet in sheets.values():
        bounds, = sheet.xpath('./table/view/filter[@class="quantitative" and @filter-group="1" and @context="true"]')
        assert bounds.get('column').endswith('[none:Order Date:qk]')
        assert (bounds.findtext('min'), bounds.findtext('max')) == (f'#{LOWER}#', f'#{UPPER}#')
    zones = root.xpath('./dashboards/dashboard/zones//zone')
    visibility_nodes = set(root.xpath('.//dashboard-zone-visibility-node/@zone-id'))
    assert len(visibility_nodes) == 6
    assert sum(zone.get('type-v2') == 'filter' for zone in zones) == 1
    assert sum(zone.get('type-v2') == 'paramctrl' for zone in zones) == 1
    for grain in GRAINS:
        name = f'{grain} Chart'
        chart = sheets[name]
        assert chart.xpath('./table/panes/pane/mark/@class') == ['Line', 'Circle']
        assert chart.xpath('./table/style/style-rule[@element="axis"]/encoding[@synchronized="true"]')
        assert ':Order Date:qk]' in chart.findtext('./table/cols') or grain == 'Week'
        assert chart.xpath('.//customized-tooltip') or chart.xpath('.//tooltip')
        matches = [zone for zone in zones if zone.get('name') == name]
        assert len(matches) == 2 and {z.get('id') for z in matches} <= visibility_nodes
        assert {z.get('type-v2') for z in matches} == {'NONE', 'setMembership'}
        assert all((z.get('hidden-by-user') == 'true') == (grain != 'Month') for z in matches)
    groups = root.xpath('./datasources/datasource/group[starts-with(@caption, "Highlight a ")]')
    assert len(groups) == 3 and all(g.find('groupfilter').get('function') == 'empty-level' for g in groups)
    param_actions = root.xpath('./actions/edit-parameter-action')
    reset_actions = root.xpath('./actions/action[starts-with(@caption, "Deselect ")]')
    names = {f'{kpi} KPI' for kpi in KPIS}
    assert {a.find('source').get('worksheet') for a in param_actions} == names
    assert {a.find('source').get('worksheet') for a in reset_actions} == names
    assert all(a.find('activation').get('type') == 'on-select' for a in param_actions + reset_actions)
    assert len(sheets['KPI Summary'].xpath('.//encodings/text')) == 8
    defs = {n.get('caption'): n for n in root.xpath('./datasources/datasource[connection]/column[calculation]')}
    checks = {'Total Sales': 'SUM([Sales])', 'Total Profit': 'SUM([Profit])',
              'Total Profit Ratio': 'SUM([Profit])/SUM([Sales])', 'Total Orders': 'COUNTD([Order ID])'}
    for key, formula in checks.items():
        assert defs[key].find('calculation').get('formula') == formula
    highlight = defs['Highlighted Period'].get('name')
    assert defs['Highlighted Orders'].find('calculation').get('formula') == f'COUNTD(IF {highlight} THEN [Order ID] END)'
    assert all(defs[f'Total {metric}'].get('name') in defs['Trend Value'].find('calculation').get('formula')
               for metric in KPIS)
    kpi_zones = {zone.get('name'): zone for zone in zones if zone.get('name') in names}
    assert set(kpi_zones) == names
    orders_zone = kpi_zones['Orders KPI']
    assert (orders_zone.get('y'), orders_zone.get('h')) == ('12500', '15000')
    assert all(kpi_zones[f'{kpi} KPI'].get('h') == '11250' for kpi in KPIS[:-1])
    assert all(int(orders_zone.get('y')) + int(orders_zone.get('h')) < int(zone.get('y'))
               for zone in zones if zone.get('type-v2') == 'NONE' and zone.get('name') in {f'{g} Chart' for g in GRAINS})
    runs = sheets['Orders KPI'].xpath('.//customized-label/formatted-text/run')
    assert len(runs) == 6 and runs[1].text == 'ORDERS'
    for definition, run in zip((defs['Total Orders'], defs['Highlighted Orders']), (runs[3], runs[5])):
        assert definition.get('default-format') == 'n#,##0'
        assert f":{definition.get('name')[1:-1]}:qk]" in run.text
    return {'dashboard': DASHBOARD, 'worksheet_count': len(sheets), 'shared_range_bindings': len(sheets),
            'visibility_bindings': len(visibility_nodes), 'set_controls': len(groups),
            'parameter_actions': len(param_actions), 'deselect_actions': len(reset_actions),
            'orders_card_height_px': 120, 'orders_card_label_and_value_bindings': 3}


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Week Chart']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 2
    data = root.findall("datasources/datasource")
    field = "Week Start"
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
    lock_path = HERE / 'inputs/source-lock.json'
    lock = json.loads(lock_path.read_text(encoding='utf-8'))
    entry, = lock['extracted_data']
    source = HERE / entry['file']
    assert source.stat().st_size == entry['bytes'] and sha(source) == entry['sha256']
    with TemporaryDirectory(prefix='verify-w22-') as scratch:
        with ZipFile(OUTPUT) as package:
            assert package.testzip() is None
            members = package.namelist()
            twb, = [name for name in members if name.endswith('.twb')]
            hyper, = [name for name in members if name.endswith('.hyper')]
            structure = etree.fromstring(package.read(twb), etree.XMLParser(no_network=True, resolve_entities=False))
            signals = verify_structure(structure, members)
            extract = Path(scratch) / 'check.hyper'
            extract.write_bytes(package.read(hyper))
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
            original_rows = read_orders(process, source)
            packaged_rows = read_orders(process, extract)
        assert Counter(packaged_rows) == Counter(original_rows)
        packaged_sha = sha(extract)
    schema = TWBEditor.open_existing(OUTPUT).validate_schema()
    assert schema.schema_available and not schema.errors
    info = distribution('cwtwb')
    assert info.version == '0.29.0a4'
    schema_result = {key: getattr(schema, key) for key in ('schema_available', 'schema_version', 'valid', 'errors', 'compatibility_warnings')}
    print(json.dumps({'output_sha256': sha(OUTPUT), 'input_sha256': entry['sha256'],
                      'source_lock_sha256': sha(lock_path), 'packaged_hyper_sha256': packaged_sha,
                      'zip_crc_ok': True, 'schema': schema_result, 'signals': signals,
                      'cwtwb': {'version': info.version, 'import_path': cwtwb.__file__,
                                'record_sha256': hashlib.sha256(info.read_text('RECORD').encode()).hexdigest(),
                                'direct_url': info.read_text('direct_url.json')},
                      'tableauhyperapi': version('tableauhyperapi'), 'business': business(original_rows)},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    verify()
