"""Verify both week grains, their Tableau wiring, and optional parent Cloud evidence."""
import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from importlib.metadata import distribution, version
from math import fsum, isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cwtwb
import tableauhyperapi
from cwtwb.validator import validate_against_schema
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
INPUT = HERE / 'inputs' / 'Sample _ Superstore.hyper'
LOCK = INPUT.parent / 'source-lock.json'
OUTPUT = HERE / 'outputs' / 'replicated-workbook.twbx'
START = date(2020, 12, 27)
END = date(2021, 11, 7)
WEEK = timedelta(weeks=1)
CATEGORIES = ('Furniture', 'Office Supplies', 'Technology')
MEASURES = ('Weekly Sales', '6 Week Moving Avg', 'Sales to Compare', 'Start Average', 'Comparison Average',
            'Difference', 'Percent Difference', 'Label Difference', 'Label Percent')
PARENT_SHA = 'f0ba2d45b4c137471c81b34f2db0ec2a15a83c2a1d58e564862bc2ef51cb42e5'


def digest(contents):
    return hashlib.sha256(contents).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def day(value):
    return date.fromisoformat(str(value))


def assert_value(actual, expected, key, tolerance=1e-8):
    assert actual is None if expected is None else actual is not None and isclose(
        actual, expected, rel_tol=0, abs_tol=tolerance), (key, actual, expected)


def read_data(endpoint, extract):
    with Connection(endpoint, INPUT) as source:
        order_table, = [t for t in source.catalog.get_table_names('Extract') if t.name.unescaped.startswith('Orders_')]
        transactions = source.execute_list_query(f'SELECT "Category", "Order Date", "Sales" FROM {order_table}')
    grouped = defaultdict(list)
    for category, order_date, sales in transactions:
        order_date = day(order_date)
        sunday = order_date - timedelta(days=(order_date.weekday() + 1) % 7)
        grouped[category, sunday].append(sales)
    weekly = {key: fsum(values) for key, values in grouped.items()}
    first, last = min(week for _, week in weekly), max(week for _, week in weekly)
    weeks = [first + i * WEEK for i in range((last - first) // WEEK + 1)]
    calendar, visible, changed = {}, {}, []
    for category in CATEGORIES:
        seen = []
        for week in weeks:
            key = category, week
            previous = [weekly[category, week - i * WEEK] for i in range(6) if (category, week - i * WEEK) in weekly]
            calendar[key] = fsum(previous) / len(previous) if previous else None
            if key in weekly:
                seen.append(week)
                window = seen[-6:]
                visible[key] = fsum(weekly[category, item] for item in window) / len(window)
                if not isclose(calendar[key], visible[key], rel_tol=0, abs_tol=1e-8):
                    changed.append({'category': category, 'week': str(week), 'visible_window': list(map(str, window)),
                                    'calendar_window': list(map(str, reversed([week - i * WEEK for i in range(6)]))),
                                    'calendar_average': calendar[key], 'visible_average': visible[key]})
    with Connection(endpoint, extract) as target:
        rows = target.execute_list_query('SELECT * FROM "Extract"."Extract"')
    actual = {(category, day(week)): (sales, average, observed) for category, week, sales, average, observed in rows}
    assert len(transactions) == 10194 and isclose(fsum(weekly.values()), 2326534.3543, rel_tol=0, abs_tol=1e-8)
    assert (len(weeks), first.isoformat(), last.isoformat()) == (209, '2019-12-29', '2023-12-24')
    assert len(rows) == len(actual) == len(calendar) == 627 and actual.keys() == calendar.keys()
    assert len(visible) == 623 and len(changed) == 10
    for key, values in actual.items():
        for found, expected in zip(values, (weekly.get(key), calendar[key], visible.get(key))):
            assert_value(found, expected, key)
    return weekly, calendar, visible, changed, (first, last), len(transactions)


def compare(averages, start, end):
    result = {}
    for category in CATEGORIES:
        a = averages.get((category, start))
        b = averages.get((category, end))
        difference = None if a is None or b is None else b - a
        ratio = difference / a if difference is not None and a else None
        result[category] = {'start_average': a, 'comparison_average': b, 'difference': difference, 'ratio': ratio}
    return result


def data_values(weekly, calendar, default):
    values = {}
    for (category, week), average in calendar.items():
        a, b, diff, ratio = default[category].values()
        numbers = (weekly.get((category, week)), average, average if week in (START, END) else None,
                   a, b, diff, ratio, diff if week == END else None, ratio if week == END else None)
        for measure, number in zip(MEASURES, numbers):
            values[category, week, measure] = number
    return values


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        return next(reader), list(reader)


def number(text):
    text = text.strip().replace(',', '').replace('$', '').replace('−', '-').replace('▼', '-').replace('▲', '')
    if text.endswith('%'):
        return float(text[:-1]) / 100
    return float(text) if text else None


def csv_week(value):
    return datetime.strptime(value, '%B %d, %Y').date()


def read_parent_evidence(case, author_sha, data, visible, changed, default):
    evidence = case / 'evidence'
    marker = read_json(evidence / 'batch-ready.json')
    review = read_json(evidence / f'api-review-{PARENT_SHA[:12]}.json')
    pair = read_json(case / review['pair'])
    numeric = read_json((case / review['pair']).with_name('numeric-reviewed.json'))
    assert marker['key'] == review['key'] == numeric['key'] == '2023-W25'
    assert marker['sha256'] == pair['replica_sha256'] == numeric['sha256'] == PARENT_SHA
    assert digest((case / 'outputs' / OUTPUT.name).read_bytes()) == PARENT_SHA
    assert pair['author_sha256'] == review['author_sha256'] == numeric['author_sha256'] == author_sha
    hashes = review['data']['file_sha256']
    for path, sha in hashes.items():
        assert digest((case / path).read_bytes()) == sha, path
    parent_exports = {}
    assert review['image_sha256'] == numeric['image_sha256']
    for receipt_path, expected_sha, expected_png in zip(pair['source_receipts'], (author_sha, PARENT_SHA), review['image_sha256']):
        receipt = read_json(case / receipt_path)
        image = receipt['image']
        assert receipt['sha256'] == expected_sha and hashes[image['path']] == image['sha256'] == expected_png
        with (case / image['path']).open('rb') as stream:
            png_header = stream.read(24)
        assert png_header[:8] == b'\x89PNG\r\n\x1a\n'
        assert [int.from_bytes(png_header[i:i+4], 'big') for i in (16, 20)] == [1600, 1600] == image['size']
        parent_exports[receipt['role']] = receipt['tables']
    author_measures = dict(zip((
        'Sales', '移动 Sales 的 平均值 (从前 5 个到后 0 个，沿着 Order Date 周)',
        '沿着 Order Date 周 的 Sales to Compare', '沿着 表(向下) 的 Sales to Compare Start',
        '沿着 表(向下) 的 Sales to Compare End', '沿着 表(向下) 的 Difference', '沿着 表(向下) 的 % Difference',
        '沿着 表(向下) 的 Label Difference', '沿着 表(向下) 的 Label Difference %'), MEASURES))
    for role, exports in parent_exports.items():
        entry = exports['category-week-data']
        _, rows = csv_rows(case / entry['path'])
        mapped = {(category, csv_week(week), author_measures[measure] if role == 'author' else measure.removeprefix('最大值 ')):
                  number(value) for category, week, measure, value in rows}
        assert len(rows) == len(mapped) == entry['rows'] == 5643 and mapped.keys() == data.keys()
        for key, value in mapped.items():
            assert_value(value, data[key], (role, key))
    _, author_rows = csv_rows(case / parent_exports['author']['dashboard-summary']['path'])
    trend = {(r[0], csv_week(r[3])): number(r[6]) for r in author_rows if r[6]}
    assert len(author_rows) == 1246 and sum(bool(r[6]) for r in author_rows) == len(trend) == len(visible)
    assert trend.keys() == visible.keys()
    for key, value in trend.items():
        assert_value(value, visible[key], key, tolerance=0.50000001)
    labels = {(r[0], csv_week(r[3])): (number(r[7]), number(r[8])) for r in author_rows if r[7] and r[8]}
    assert labels.keys() == {(category, END) for category in CATEGORIES}
    for (category, week), (ratio, difference) in labels.items():
        assert_value(ratio, default[category]['ratio'], (category, week), tolerance=0.000500001)
        assert_value(difference, default[category]['difference'], (category, week), tolerance=0.50000001)
    expected_changes = review['data']['exports']['author_dashboard']['trend_values_differing_from_complete_calendar_at_display_precision']
    assert {(x['category'], x['week']) for x in changed} == {(x['category'], x['week']) for x in expected_changes}
    _, parent_rows = csv_rows(case / parent_exports['replica']['dashboard-summary']['path'])
    assert len(parent_rows) == 1881
    return {'original_sha256': PARENT_SHA, 'author_sha256': author_sha, 'reference_file_sha256': hashes,
            'complete_calendar_values_compared_per_side': len(data), 'author_trend_values_compared': len(trend),
            'author_default_label_pairs_compared': len(labels), 'parent_dashboard_csv_rows': len(parent_rows)}


def verify_structure(workbook):
    assert workbook.xpath('/workbook/dashboards/dashboard/@name') == ['Weekly Sales Comparison']
    assert workbook.xpath('//window[@maximized="true"]/@name') == ['Weekly Sales Comparison']
    assert workbook.xpath('//dashboard/size/@maxwidth | //dashboard/size/@maxheight') == ['800', '800']
    assert workbook.xpath('//dashboard//zone[@name]/@name') == ['Viz', 'Selected Weeks']
    chart, dates = workbook.xpath('//dashboard//zone[@name]')
    assert int(chart.get('y')) + int(chart.get('h')) == int(dates.get('y'))
    assert int(chart.get('h')) >= 80000 and int(dates.get('fixed-size')) == 38
    assert 'averages up to six weeks with sales' in ''.join(workbook.xpath('//dashboard//zone//run/text()'))
    viz, data, date_strip = workbook.xpath('/workbook/worksheets/worksheet')
    assert [sheet.get('name') for sheet in (viz, data, date_strip)] == ['Viz', 'Data', 'Selected Weeks']
    fields = {x.get('caption', x.get('name').strip('[]')): x for x in workbook.xpath('/workbook/datasources/datasource/column')}
    formulas = {name: field.find('calculation').get('formula') for name, field in fields.items() if field.find('calculation') is not None}
    names = {key: field.get('name') for key, field in fields.items()}
    panes = viz.xpath('table/panes/pane')
    assert [pane.find('mark').get('class') for pane in panes] == ['Line', 'Line']
    trend, connector = (pane.get('y-axis-name') for pane in panes)
    assert trend.endswith('[max:Visible 6 Week Moving Avg:qk]') and names['Comparison Connector'][1:-1] in connector
    shelf = viz.findtext('table/rows')
    assert shelf.endswith(f'.[none:Category:nk] * ({trend} + {connector}))')
    axis, = viz.xpath('table/style/style-rule[@element="axis"]')
    assert axis.xpath('encoding[@synchronized="true" and @fold="true"]/@field') == [connector]
    assert axis.xpath('format[@attr="display" and @value="false"]/@field') == [connector]
    assert axis.xpath('format[@attr="title" and @value="6 Week Moving Avg"]/@field') == [trend]
    assert fields['Visible 6 Week Moving Avg'].get('default-format') == 'n"$"#,##0;-"$"#,##0'
    assert viz.xpath('.//format[@attr="mark-line-pattern"]/@value') == ['dotted']
    assert len(viz.xpath('.//customized-tooltip')) == 2
    labels = panes[1].xpath('customized-label//run/text()')
    assert len(labels) == 3 and names['Visible Label Percent'][1:-1] in labels[0]
    assert names['Visible Label Difference'][1:-1] in labels[2]
    assert formulas['Has Weekly Sales'] == 'NOT ISNULL([Weekly Sales])'
    filters = viz.xpath('table/view/filter')
    assert len(filters) == 1 and names['Has Weekly Sales'][1:-1] in filters[0].get('column')
    assert filters[0].xpath('.//groupfilter/@member') == ['true']
    assert names['Has Weekly Sales'][1:-1] not in etree.tostring(data, encoding='unicode')
    refs = viz.xpath('.//reference-line')
    assert len(refs) == 2 and all(ref.get('label-type') == 'none' and ref.get('scope') == 'per-pane'
                                  and ref.get('axis-column') == viz.findtext('table/cols') for ref in refs)
    dates = date_strip.xpath('table/panes/pane/customized-label//run/text()')
    assert len(dates) == 4 and dates[0].strip() == 'Start Week' and dates[2].strip() == 'Comparison Week'
    for index, key in enumerate(('Start Week Marker', 'Comparison Week Marker')):
        assert formulas[key] == f'[Parameters].[Parameter {index + 1}]'
        assert names[key][1:-1] in refs[index].get('value-column') in dates[2 * index + 1]
    actions = workbook.xpath('/workbook/actions/edit-parameter-action')
    assert [a.find('activation').get('type') for a in actions] == ['on-select', 'on-hover']
    for index, action in enumerate(actions, 1):
        assert action.find('source').get('worksheet') == 'Viz'
        assert action.find('clear-option').get('type') == 'do-nothing'
        assert action.find('agg-type').get('type') == 'attr'
        assert action.xpath('params/param[@name="source-field"]/@value') == [viz.findtext('table/cols')]
        assert action.xpath('params/param[@name="target-parameter"]/@value') == [f'[Parameters].[Parameter {index}]']
    assert workbook.xpath('//datasource[@name="Parameters"]/column/@value') == ['#2020-12-27#', '#2021-11-07#']
    assert workbook.xpath('//connection[@class="hyper"]/@dbname') == ['weekly-sales.hyper']
    for prefix in ('', 'Visible '):
        start, end, diff = (names[f'{prefix}{caption}'] for caption in ('Start Average', 'Comparison Average', 'Difference'))
        for key, marker in [('Start Average', 'Start Week Marker'), ('Comparison Average', 'Comparison Week Marker')]:
            assert formulas[prefix + key] == f'{{ FIXED [Category] : MAX(IF [Week of Order Date] = {names[marker]} THEN [{prefix}6 Week Moving Avg] END) }}'
        assert formulas[prefix + 'Difference'] == f'{end} - {start}'
        assert formulas[prefix + 'Percent Difference'] == f'IF {start} <> 0 THEN {diff} / {start} END'
        for key, measure in [('Label Difference', 'Difference'), ('Label Percent', 'Percent Difference')]:
            assert formulas[prefix + key] == f"IF [Week of Order Date] = {names['Comparison Week Marker']} THEN {names[prefix + measure]} END"
    connector_formula = formulas['Comparison Connector']
    assert all(names[name] in connector_formula for name in ('Visible Difference', 'Visible Start Average', 'Start Week Marker', 'Comparison Week Marker'))
    assert 'DATEDIFF' in connector_formula and 'ELSE' in connector_formula
    assert formulas['Sales to Compare'] == (f"IF [Week of Order Date] = {names['Start Week Marker']} OR "
                                           f"[Week of Order Date] = {names['Comparison Week Marker']} THEN [6 Week Moving Avg] END")
    assert '[tdy:Week of Order Date:ok]' in data.findtext('table/rows') and '[none:Category:nk]' in data.findtext('table/rows')
    members = data.xpath('.//filter//groupfilter[@member]/@member')
    assert len(members) == 9 and all(any(f'[max:{names[m][1:-1]}:qk]' in value for value in members) for m in MEASURES)
    return {'categories': list(CATEGORIES), 'synchronized_y_axes': True, 'comparison_axis_hidden': True,
            'primary_axis_title': '6 Week Moving Avg', 'primary_axis_number_format': fields['Visible 6 Week Moving Avg'].get('default-format'),
            'chart_zone_height_px': int(chart.get('h')) * 800 / 100000, 'date_strip_height_px': 38}


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Viz']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 2
    data = root.findall("datasources/datasource")
    field = "Week of Order Date"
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


def verify(parent_case=None):
    verify_date_tooltip(Path(__file__).resolve().parent / "outputs" / "replicated-workbook.twbx")
    lock = read_json(LOCK)
    entry, = lock['extracted_data']
    assert lock['source_workbook_used_by_builder'] is False
    assert (entry['file'], entry['bytes'], entry['sha256']) == (f'inputs/{INPUT.name}', INPUT.stat().st_size, digest(INPUT.read_bytes()))
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary, ZipFile(OUTPUT) as archive:
        assert set(archive.namelist()) == {'replicated-workbook.twb', 'weekly-sales.hyper'}
        assert archive.testzip() is None
        workbook_bytes = archive.read('replicated-workbook.twb')
        workbook = etree.fromstring(workbook_bytes, etree.XMLParser(no_network=True, resolve_entities=False))
        schema = validate_against_schema(workbook)
        assert schema.schema_available and not schema.errors, schema.errors
        layout = verify_structure(workbook)
        extract = Path(temporary) / 'weekly-sales.hyper'
        extract.write_bytes(archive.read(extract.name))
        extract_sha = digest(extract.read_bytes())
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
            weekly, calendar, visible, changed, (first, last), order_count = read_data(process.endpoint, extract)
    default = compare(visible, START, END)
    data_default = compare(calendar, START, END)
    reversed_pair = compare(visible, END, START)
    same_week = compare(visible, START, START)
    missing = {(category, week) for category, week in calendar if (category, week) not in visible}
    sparse_week = date(2020, 2, 23)
    assert missing == {(category, week) for week in (first, sparse_week) for category in ('Furniture', 'Technology')}
    for category, expected_diff, expected_ratio in zip(CATEGORIES, (-1481.766633333333, -1395.6105, -740.685666666667),
                                                       (-0.23516071786999185, -0.3401372594784682, -0.15202264983596078)):
        assert_value(default[category]['difference'], expected_diff, category)
        assert_value(default[category]['ratio'], expected_ratio, category)
        assert_value(reversed_pair[category]['difference'], -expected_diff, category)
        assert default[category] == data_default[category]
        assert same_week[category]['difference'] == same_week[category]['ratio'] == 0
    sparse_calendar = compare(calendar, sparse_week, END)
    sparse_visible = compare(visible, sparse_week, END)
    for category, expected in (('Furniture', 873.1864), ('Technology', 572.254)):
        assert_value(sparse_calendar[category]['start_average'], expected, category)
        assert all(sparse_visible[category][name] is None for name in ('start_average', 'difference', 'ratio'))
    assert sparse_visible['Office Supplies'] == sparse_calendar['Office Supplies']
    assert compare({('Furniture', START): 0, ('Furniture', END): 1}, START, END)['Furniture']['ratio'] is None
    data = data_values(weekly, calendar, data_default)
    blanks = sum(value is None for value in data.values())
    assert len(data) == 5643 and blanks == 1875
    dist = distribution('cwtwb')
    assert dist.version == '0.29.0a4'
    metadata_hashes = {item.name: digest(item.locate().read_bytes()) for item in dist.files
                       if item.name in ('METADATA', 'WHEEL', 'RECORD') and str(item.parent).startswith('cwtwb-')}
    return {
        'signals': {'package-default': 'pass', 'action-wiring': 'pass', 'weekly-calculations': 'pass',
                    'zip_crc_all_members': 'pass', 'operational_action_test': 'pending', 'candidate_cloud': 'pending'},
        'package_sha256': digest(OUTPUT.read_bytes()),
        'script_sha256': {f: digest((HERE / f).read_bytes()) for f in ('build_replication.py', 'verify_replication.py')},
        'input_sha256': {f'inputs/{p.name}': digest(p.read_bytes()) for p in (INPUT, LOCK)},
        'package_members_sha256': {'replicated-workbook.twb': digest(workbook_bytes), 'weekly-sales.hyper': extract_sha},
        'sdk': {'channel': 'local-sdk', 'distribution': dist.metadata['Name'], 'version': dist.version,
                'import_path': cwtwb.__file__, 'interpreter': sys.executable, 'installer': dist.read_text('INSTALLER').strip(),
                'direct_url': dist.read_text('direct_url.json'), 'installed_dist_info_sha256': metadata_hashes,
                'git_sha': None, 'dirty': None},
        'hyper_api': {'version': version('tableauhyperapi'), 'import_path': tableauhyperapi.__file__},
        'schema': {k: getattr(schema, k) for k in ('schema_available', 'schema_version', 'valid', 'errors', 'compatibility_warnings')},
        'layout': layout,
        'results': {'order_rows': order_count, 'source_sales_total': fsum(weekly.values()), 'week_range': [str(first), str(last)],
                    'category_week_rows': len(calendar), 'complete_calendar_data_values': len(data), 'complete_calendar_data_blanks': blanks,
                    'visible_category_week_rows': len(visible), 'calendar_average_nulls': sum(x is None for x in calendar.values()),
                    'missing_sales': [{'category': c, 'week': str(w), 'calendar_average': calendar[c, w], 'visible_average': None}
                                      for c, w in sorted(missing)],
                    'changed_visible_windows': changed, 'start_week': str(START), 'comparison_week': str(END),
                    'defaults': default, 'data_defaults': data_default, 'reversed_pair': reversed_pair, 'same_week': same_week,
                    'sparse_week_start': {'week': str(sparse_week), 'calendar': sparse_calendar, 'visible': sparse_visible},
                    'zero_denominator_probe': 'null ratio'},
        'parent_cloud_evidence': read_parent_evidence(parent_case, lock['source_workbook']['sha256'], data, visible, changed, default)
        if parent_case else None,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent-case', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.parent_case), ensure_ascii=False, indent=2))
