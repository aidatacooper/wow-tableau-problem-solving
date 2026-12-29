"""Check the packaged contract and recompute expected values directly from Hyper."""
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
DEFAULT = frozenset(date(2022, month, 1) for month in range(9, 13))


def totals():
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf8'))
    record, = lock['extracted_data']
    path = HERE / record['file']
    assert hashlib.sha256(path.read_bytes()).hexdigest() == record['sha256']
    monthly, daily = defaultdict(Decimal), defaultdict(Decimal)
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hyper:
        with Connection(hyper.endpoint, str(path)) as connection:
            rows = connection.execute_list_query('SELECT "Order Date", "Region", "Sales" FROM "Extract"."Extract"')
    for value, region, sales in rows:
        day = date.fromisoformat(str(value))
        amount = Decimal(str(sales)).quantize(Decimal('0.0001'))
        monthly[day.replace(day=1)] += amount
        if day.replace(day=1) in DEFAULT:
            daily[region, day] += amount
    return record, len(rows), monthly, daily


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Line Chart']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 1
    data = root.findall("datasources/datasource")
    field = "Order Date"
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
    output = HERE / 'outputs/replicated-workbook.twbx'
    record, count, monthly, daily = totals()
    # acceptance: locked-package, monthly-default, daily-default
    assert count == 10194 and len(monthly) == 48
    assert min(monthly) == date(2021, 1, 1) and max(monthly) == date(2024, 12, 1)
    assert max(monthly.values()) == Decimal('118454.505')
    assert len(daily) == 301 and sum(daily.values()) == Decimal('247539.3002')
    assert {day.replace(day=1) for _, day in daily} == DEFAULT
    assert {region for region, _ in daily} == {'Central', 'East', 'South', 'West'}
    peaks = {region: max(total for (r, _), total in daily.items() if r == region)
             for region, _ in daily}
    assert {r: round(s / 1000, 2) for r, s in peaks.items()} == {
        'Central': Decimal('4.91'), 'East': Decimal('11.35'),
        'South': Decimal('3.63'), 'West': Decimal('6.96'),
    }
    with ZipFile(output) as package:
        member, = [name for name in package.namelist() if name.endswith('.hyper')]
        assert hashlib.sha256(package.read(member)).hexdigest() == record['sha256']
    root = load_workbook_root(output)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema
    assert root.xpath('string(.//connection[@class="hyper"]/@dbname)') == member
    dash, = root.xpath('dashboards/dashboard[@name="Brush Filter"]')
    assert dash.xpath('size/@maxwidth') == ['1366'] and dash.xpath('size/@maxheight') == ['768']
    assert dash.xpath('.//zone[@name]/@name') == ['Bar Chart', 'Line Chart']
    assert root.xpath('windows/window[@maximized="true"]/@name') == ['Brush Filter']
    source, = root.xpath('datasources/datasource[connection]')
    field = {column.get('caption', column.get('name').strip('[]')): column.get('name').strip('[]')
             for column in source.findall('column')}
    group = source.xpath('group[@caption="Order Date Month Set"]')[0]
    assert set(group.xpath('.//groupfilter/@member')) == {f'#{day}#' for day in DEFAULT}
    assert set(group.xpath('.//groupfilter/@level')) == {f'[{field["Order Date Month"]}]'}
    formula = {column.get('caption'): column.xpath('string(calculation/@formula)')
               for column in source.xpath('column[calculation]')}
    assert formula['Monthly Sales'] == formula['Selected Sales'] == '[Sales]'
    assert f'FIXED [{field["Order Date Month"]}]: SUM([Sales])' in formula['Max Monthly Sales']
    assert formula['In Selection'] == '[Order Date Month Set]'
    assert all('[Order Date Month Set]' in formula[name] for name in ('Min Date', 'Max Date'))
    assert "DATEADD('day', -1" in formula['Max Date']
    bar, line = root.xpath('worksheets/worksheet')
    assert bar.xpath('.//mark/@class') == ['Bar', 'Bar']
    assert f':{field["Order Date Month"]}:qk]' in bar.findtext('table/cols')
    assert f'[sum:{field["Monthly Sales"]}:qk]' in bar.findtext('table/rows')
    assert f'[min:{field["Max Monthly Sales"]}:qk]' in bar.findtext('table/rows')
    assert bar.xpath('.//encoding[@fold="true"]/@synchronized') == ['true']
    assert len(bar.xpath('.//encodings/color[contains(@column,"io:Order Date Month Set")]')) == 2
    assert line.xpath('.//mark/@class') == ['Line']
    assert '[none:Order Date:qk]' in line.findtext('table/cols')
    assert '[none:Region:nk]' in line.findtext('table/rows')
    assert f'[sum:{field["Selected Sales"]}:qk]' in line.findtext('table/rows')
    assert line.xpath('.//filter/groupfilter/@member') == ['true']
    assert field['In Selection'] in line.xpath('string(.//filter/@column)')
    title = ''.join(line.xpath('layout-options/title//run/text()'))
    assert all(f'[none:{field[name]}:qk]' in title for name in ('Min Date', 'Max Date'))
    # acceptance: native-action-wiring
    select, = root.xpath('actions/edit-group-action[@caption="Select Months"]')
    assert select.find('source').attrib['worksheet'] == 'Bar Chart'
    assert select.find('activation').attrib['type'] == 'on-select'
    assert select.xpath('params/param[@name="selection-clear-set-option"]/@value') == ['do-nothing']
    assert select.xpath('params/param[@name="add-or-remove-marks"]/@value') == ['assign']
    assert select.xpath('string(params/param[@name="target-group"]/@value)').endswith('.[Order Date Month Set]')
    deselect, = root.xpath('actions/action[@caption="Deselect Marks"]')
    assert deselect.find('activation').attrib['auto-clear'] == 'true'
    assert deselect.find('source').attrib['worksheet'] == 'Bar Chart'
    link = unquote(deselect.find('link').attrib['expression'])
    assert link.startswith('tsl:Bar Chart?') and f'[{field["False"]}]~s0=' in link and f'[{field["True"]}]~na>' in link
    assert bar.xpath('.//filter[contains(@column,"Action (False)")]/groupfilter/@member') == ['false']
    print(json.dumps({'rows': count, 'months': len(monthly), 'brush_ceiling': str(max(monthly.values())),
                      'default_daily_points': len(daily), 'default_sales': str(sum(daily.values())),
                      'default_monthly': {str(m): str(monthly[m]) for m in sorted(DEFAULT)},
                      'region_daily_peaks': {r: str(peaks[r]) for r in sorted(peaks)},
                      'strict_xsd_errors': schema.errors, 'xsd_compatibility_warnings': schema.compatibility_warnings}, indent=2))


if __name__ == '__main__':
    verify()
