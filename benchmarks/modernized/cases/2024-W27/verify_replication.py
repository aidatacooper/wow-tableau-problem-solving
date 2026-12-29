"""Verify the packaged workbook structure and independently aggregate the locked Hyper."""

from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
PACKAGE = CASE / 'outputs/replicated-workbook.twbx'
TODAY = date(2024, 7, 3)
SERIES = ('YTD Sales', 'PYTD Sales')


def digest(data):
    return sha256(data).hexdigest()


def locked_input():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_text('utf8'))
    (record,) = lock['extracted_data']
    source = CASE / record['file']
    data = source.read_bytes()
    assert len(data) == record['bytes'] and digest(data) == record['sha256'], '超出锁定输入'
    return source, data


def rows():
    source, _ = locked_input()
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, source) as connection:
            records = connection.execute_list_query('SELECT "Order Date", "Sales" FROM "Extract"."Extract"')
    return [(date(day.year, day.month, day.day), Decimal(str(sales))) for day, sales in records]


def summarize(records, year=2024, grain='month', start=None, end=None):
    start = start or date(year, 1, 1)
    end = min(end or date(year, 12, 31), TODAY if year == TODAY.year else date(year, 12, 31))
    periods = defaultdict(Decimal)
    totals = defaultdict(Decimal)
    for order, sales in records:
        if order > TODAY or order.year not in (year, year - 1):
            continue
        aligned = date(year, order.month, min(order.day, monthrange(year, order.month)[1]))
        if not start <= aligned <= end:
            continue
        bucket = aligned.replace(day=1) if grain == 'month' else aligned - timedelta(days=(aligned.weekday() + 1) % 7)
        measure = SERIES[year - order.year]
        periods[bucket, measure] += sales
        totals[measure] += sales
    previous = totals.get(SERIES[1])
    current = totals.get(SERIES[0])
    delta = (current - previous) / previous if current is not None and previous else None
    return dict(periods), dict(totals), delta


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Chart']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 1
    data = root.findall("datasources/datasource")
    field = "Date to Display"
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
    ref = exact
    for pane in panes:
        runs = pane.findall("customized-tooltip/formatted-text/run")
        dates = [r.text for r in runs if r.text and r.text.startswith("<[") and f":{key}:" in r.text]
        assert dates == [f"<{ref}>"], dates


def verify_structure():
    verify_date_tooltip(Path(__file__).resolve().parent / "outputs" / "replicated-workbook.twbx")
    # acceptance: locked-input-and-default, dashboard-structure
    source, data = locked_input()
    with ZipFile(PACKAGE) as archive:
        (twb,) = (n for n in archive.namelist() if n.endswith('.twb'))
        (packed_source,) = (n for n in archive.namelist() if n.endswith('.hyper'))
        assert Path(packed_source).name == source.name and archive.read(packed_source) == data
        book = ET.fromstring(archive.read(twb))
    dashboard = book.find('./dashboards/dashboard')
    name = '2024_07_03_WW27_Date_Filtering'
    assert dashboard.get('name') == name
    assert book.find(f'./windows/window[@name="{name}"]').get('maximized') == 'true'
    assert set(dashboard.find('size').get(key) for key in ('minwidth', 'maxwidth')) == {'700'}
    assert set(dashboard.find('size').get(key) for key in ('minheight', 'maxheight')) == {'400'}
    params = {c.get('caption'): c for c in book.findall('./datasources/datasource[@name="Parameters"]/column')}
    assert [params[key].get('value') for key in ('pYear', 'pDatePart', 'pToday')] == ['2024', '"month"', '#2024-07-03#']
    assert [m.get('value') for m in params['pYear'].findall('members/member')] == ['2021', '2022', '2023', '2024']
    assert [m.get('alias') for m in params['pDatePart'].findall('members/member')] == ['Month', 'Week']
    zones = dashboard.findall('./zones//zone')
    controls = {z.get('param') for z in zones if z.get('type-v2') == 'paramctrl'}
    assert controls == {f'[Parameters].{params[key].get("name")}' for key in ('pYear', 'pDatePart')}
    (slider,) = (z for z in zones if z.get('type-v2') == 'filter')
    assert slider.get('values') == 'relevant' and slider.get('show-slider') == 'true'
    source_def = book.find('./datasources/datasource/connection/..')
    fields = {c.get('caption'): c.get('name').strip('[]') for c in source_def.findall('column') if c.find('calculation') is not None}
    assert set(fields) == {'Date Baseline', 'Eligible Date', 'Date to Display', *SERIES, '%Diff'}
    assert slider.get('param').endswith(f'.[none:{fields["Date Baseline"]}:qk]')
    sheets = {s.get('name'): s for s in book.findall('./worksheets/worksheet')}
    assert set(sheets) == {'Chart', 'KPI', 'Prior KPI'}
    for sheet in sheets.values():
        ranges = sheet.findall('./table/view/filter[@class="quantitative"]')
        assert len(ranges) == 1 and ranges[0].get('column') == slider.get('param')
        assert ranges[0].get('filter-group') == '1' and len(ranges[0]) == 0
        eligible = sheet.find('./table/view/filter[@filter-group="2"]')
        assert eligible.get('column').endswith(f'.[none:{fields["Eligible Date"]}:nk]')
        assert eligible.find('groupfilter').get('member') == 'true'
    chart = sheets['Chart']
    assert chart.find('./table/cols').text.endswith(f'.[none:{fields["Date to Display"]}:qk]')
    assert chart.find('./table/rows').text.endswith('.[Multiple Values]')
    assert chart.find('.//mark').get('class') == 'Line'
    chart_filter = next(f for f in chart.findall('./table/view/filter') if f.get('column').endswith('.[:Measure Names]'))
    assert {next(name for name in SERIES if fields[name] in m.get('member'))
            for m in chart_filter.findall('groupfilter/groupfilter')} == set(SERIES)
    for name, metrics in {'KPI': [SERIES[0]], 'Prior KPI': ['%Diff', SERIES[1]]}.items():
        bindings = [e.get('column') for e in sheets[name].findall('.//encodings/text')]
        assert len(bindings) == len(metrics)
        assert all(any(fields[metric] in binding for binding in bindings) for metric in metrics)


def verify_data():
    # acceptance: independent-date-math
    records = rows()
    assert len(records) == 8050 and min(day for day, _ in records) == date(2021, 1, 3)
    assert max(day for day, _ in records) == TODAY
    periods, totals, delta = summarize(records)
    expected = [
        ('44259.214', '18830.331'), ('20301.1334', '22978.815'), ('60728.4808', '53031.069'),
        ('36779.0361', '38829.159'), ('45155.4822', '57042.838'), ('53056.0777', '40937.148'),
        ('7772.426', '3344.862'),
    ]
    assert len(periods) == 14
    for month, values in enumerate(expected, start=1):
        for measure, value in zip(SERIES, values):
            assert abs(periods[date(2024, month, 1), measure] - Decimal(value)) < Decimal('0.0001')
    weekly, weekly_totals, _ = summarize(records, grain='week')
    assert weekly_totals == totals and len(weekly) > len(periods)
    assert min(day for day, _ in weekly) == date(2023, 12, 31)
    history, _, _ = summarize(records, year=2023)
    assert {day.month for day, _ in history} == set(range(1, 13))
    february, _, _ = summarize(records, start=date(2024, 2, 1), end=date(2024, 2, 29))
    assert february == {key: value for key, value in periods.items() if key[0].month == 2}
    _, earliest, earliest_delta = summarize(records, year=2021)
    assert set(earliest) == {SERIES[0]} and earliest_delta is None
    print('默认月标记', len(periods), '默认周标记', len(weekly))
    print('默认 KPI', str(totals[SERIES[0]]), str(totals[SERIES[1]]), str(delta))


if __name__ == '__main__':
    verify_structure()
    verify_data()
    print('PASS', digest(PACKAGE.read_bytes()))
