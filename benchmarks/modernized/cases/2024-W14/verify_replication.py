"""独立验算锁定数据、衍生坐标和打包后的 Tableau 绑定。"""
import hashlib
import json
from collections import defaultdict
from math import atan2, ceil, hypot, isclose, isqrt, pi, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
PACKAGE = HERE / 'outputs/replicated-workbook.twbx'


def verify_data(connection, source):
    # acceptance: locked-facts, gauge-geometry, top-n-model
    with Connection(connection, source) as locked:
        maker = next(t for t in locked.catalog.get_table_names('Extract') if t.name.unescaped.startswith('Manufacturers_'))
        facts = locked.execute_list_query(
            f'SELECT "Manufacturer", SUM("Profit"), SUM("Sales") FROM {maker} GROUP BY 1 ORDER BY 3 DESC, 1 ASC')
    with TemporaryDirectory() as temp, ZipFile(PACKAGE) as archive:
        member, = (name for name in archive.namelist() if name.endswith('.hyper'))
        extract = Path(temp) / 'replica.hyper'
        extract.write_bytes(archive.read(member))
        with Connection(connection, extract) as replica:
            values = replica.execute_list_query('SELECT * FROM "Extract"."Extract"')

    by_rank = defaultdict(list)
    for name, rank, profit, sales, ratio, goal, status, sweep, part, color, vertex, x, poly_y, text_y, label in values:
        expected_name, expected_profit, expected_sales = facts[rank - 1]
        assert name == expected_name and profit == expected_profit and sales == expected_sales, (rank, name)
        expected = expected_profit / expected_sales
        assert ratio == expected and goal == .15
        assert status == ('Failure' if expected < 0 else 'Concern' if expected < .15 else 'Success')
        assert isclose(sweep, max(0, min(1, .5 + expected / .6)), abs_tol=1e-12)
        by_rank[rank].append((part, color, vertex, x, poly_y, text_y, label))

    assert len(facts) == 177 and sorted(by_rank) == list(range(1, 178))
    assert [f[0] for f in facts[:7]] == ['Hon', 'Global', 'Canon', 'GBC', 'Fellowes', 'Logitech', 'Hewlett-Packard']
    for rank, rows in by_rank.items():
        name, profit, sales = facts[rank - 1]
        labels = {part: label for part, _, vertex, _, poly_y, text_y, label in rows if text_y is not None}
        assert labels == {'Manufacturer': name, 'BAN': f'{profit / sales:.1%}', 'Goal': '15%'}
        assert sum(r[5] is not None for r in rows) == 3
        parts = defaultdict(list)
        for part, color, vertex, x, y, _, _ in rows:
            if y is not None:
                parts[part].append((vertex, atan2(x, y), hypot(x, y), color))
        for part, (extent, radii, color) in {
            'Legend Failure': ((-pi / 2, 0), (.38, .41), 'Failure'),
            'Legend Concern': ((0, pi / 4), (.38, .41), 'Concern'),
            'Legend Success': ((pi / 4, pi / 2), (.38, .41), 'Success'),
            'Actual Goal': ((.77667154, .79412479), (.43, .61), 'Goal'),
        }.items():
            vertices = parts.pop(part)
            assert len(vertices) == (4 if part == 'Actual Goal' else 100)
            assert {v[3] for v in vertices} == {color}
            assert all(isclose(actual, expected, abs_tol=1e-7) for actual, expected in zip(
                (min(v[1] for v in vertices), max(v[1] for v in vertices),
                 min(v[2] for v in vertices), max(v[2] for v in vertices)), (*extent, *radii)))
        end = max(-pi / 2, min(pi / 2, profit / sales * pi / .6))
        expected_parts = {}
        for left, right, suffix in [(-pi / 2, .77667154, 'left'), (.79412479, pi / 2, 'right')]:
            if min(right, end) > left:
                expected_parts[f'Actual {suffix}'] = (left, min(right, end))
            if max(left, end) < right:
                expected_parts[f'Background {suffix}'] = (max(left, end), right)
        assert parts.keys() == expected_parts.keys(), name
        for part, vertices in parts.items():
            start, stop = expected_parts[part]
            vertices.sort()
            assert [v[0] for v in vertices] == list(range(100))
            assert all(isclose(v[1], start + (stop - start) * min(i, 99 - i) / 49, abs_tol=1e-10)
                       for i, v in enumerate(vertices)), (name, part)
            assert all(isclose(v[2], radii, abs_tol=1e-10) for v, radii in zip(vertices, [.43] * 50 + [.58] * 50))
            status = 'Failure' if profit < 0 else 'Concern' if profit / sales < .15 else 'Success'
            assert {v[3] for v in vertices} == {status if part.startswith('Actual') else 'Background'}

    for n in range(5, 82):
        for columns in (isqrt(n), ceil(n / round(sqrt(n)))):
            cells = [divmod(rank - 1, columns) for rank in by_rank if rank <= n]
            assert sorted(cells) == [divmod(index, columns) for index in range(n)]
        assert ceil(n / round(sqrt(n))) >= ceil(n / ceil(n / round(sqrt(n))))
    return facts, len(values)


def check_button(zone, target_id, caption):
    # Tableau's legacy type and type-v2 both identify dashboard objects.
    # Require a single declaration plus the actual destination window action.
    types = [zone.get(key) for key in ('type', 'type-v2') if key in zone.attrib]
    assert types == ['dashboard-object'], types
    button, = zone.findall('button')
    assert button.attrib == {'action': f'tabdoc:goto-sheet window-id="{target_id}"', 'button-type': 'text'}
    assert button.findtext('button-visual-state/caption') == caption


def verify_bindings():
    # acceptance: workbook-contract, top-n-model
    with ZipFile(PACKAGE) as archive:
        member, = (name for name in archive.namelist() if name.endswith('.twb'))
        root = ET.fromstring(archive.read(member))
    parameter = root.find("datasources/datasource[@name='Parameters']/column[@caption='Top N']")
    assert parameter.get('value') == '7' and parameter.find('range').attrib == {
        'min': '5', 'max': '81', 'granularity': '1'}
    calculations = {column.get('caption'): calc.get('formula') for column in root.findall('datasources/datasource/column')
                    if (calc := column.find('calculation')) is not None}
    for feature in ('BasicButtonObject', 'BasicButtonObjectTextSupport', 'NavigationAction'):
        assert root.find('document-format-change-manifest/' + feature) is not None
    reference = '[Parameters].[Parameter 1]'
    assert calculations['Show Manufacturer'] == f'[Sales Rank] <= {reference}'
    assert calculations['Original Columns'] == f'INT(SQRT({reference}))'
    assert calculations['Wide Columns'] == f'INT(CEILING({reference} / ROUND(SQRT({reference}), 0)))'
    label_styles = {
        'Manufacturer label': ('[Part] = "Manufacturer"', '11'),
        'Goal label': ('[Part] = "Goal"', '9'),
        'Large ratio label': (f'[Part] = "BAN" AND {reference} <= 9', '18'),
        'Medium ratio label': (f'[Part] = "BAN" AND {reference} > 9 AND {reference} <= 25', '12'),
        'Small ratio label': (f'[Part] = "BAN" AND {reference} > 25', '8'),
    }
    for name, (condition, _) in label_styles.items():
        assert calculations[name] == f'IF {condition} THEN [Gauge Label] ELSE "" END'
    original = 'Profit Ratio Gauges'
    wide = 'Profit Ratio Gauges - Wide Trellis'
    assert not root.findall('.//nav-action')
    assert root.find('actions') is None
    windows = {win.get('name'): win.find('simple-id').get('uuid')
               for win in root.findall("windows/window[@class='dashboard']")}
    assert set(windows) == {original, wide} and len(set(windows.values())) == 2
    navigation = {
        original: (wide, "View Jack's Dynamic Trellis Version"),
        wide: (original, 'View the Original Dynamic Trellis'),
    }
    for dashboard, variant in [(original, 'Original'), (wide, 'Wide')]:
        sheet_name = f'Trellis - {variant}'
        dash = root.find(f"dashboards/dashboard[@name='{dashboard}']")
        assert dash.find('size').get('maxwidth') == '1300' and dash.find('size').get('maxheight') == '860'
        assert dash.find(f".//zone[@name='{sheet_name}']") is not None
        header, = [item for item in dash.findall("zones/zone[@type-v2='layout-flow']")
                   if item.find("zone[@mode='slider']") is not None]
        instructions, slider, guidance = header.findall('zone')
        grid = dash.find(f".//zone[@name='{sheet_name}']")
        assert int(header.get('y')) + int(header.get('h')) < int(grid.get('y'))
        assert slider.get('param') == reference
        assert instructions.findall('formatted-text/run')[1].text == f'<{reference}>'
        assert instructions.findtext('formatted-text/run') == 'Profit Ratio vs Goal (15%) for the top '
        assert guidance.findtext('formatted-text/run') == 'Manufacturers by Sales. Use the slider to change the count.'
        for left, right in ((instructions, slider), (slider, guidance)):
            assert abs(int(left.get('x')) + int(left.get('w')) - int(right.get('x'))) <= 1
        zone, = [item for item in dash.findall('zones/zone') if item.find('button') is not None]
        assert tuple(zone.get(key) for key in ('x', 'y', 'w', 'h')) == ('75000', '1200', '24100', '4600')
        target, caption = navigation[dashboard]
        assert windows[target] and windows[target] != windows[dashboard]
        check_button(zone, windows[target], caption)
        sheet = root.find(f"worksheets/worksheet[@name='{sheet_name}']/table")
        assert f'{variant} Row' in sheet.findtext('rows') and f'{variant} Column' in sheet.findtext('cols')
        assert calculations[f'{variant} Row'] == f'INT(([Sales Rank] - 1) / [{variant} Columns])'
        assert calculations[f'{variant} Column'] == f'([Sales Rank] - 1) % [{variant} Columns]'
        polygon, text = sheet.findall('panes/pane')
        assert polygon.find('mark').get('class') == 'Polygon' and 'Vertex Path' in polygon.find('encodings/path').get('column')
        assert text.find('mark').get('class') == 'Text' and 'Gauge Label' in text.find('encodings/text').get('column')
        assert text.find('encodings/size') is None
        runs = text.findall('customized-label/formatted-text/run')
        assert len(runs) == len(label_styles)
        for (name, (_, size)), run in zip(label_styles.items(), runs, strict=True):
            assert f':{name}:' in run.text and run.get('fontsize') == size
        assert all('Profit Ratio' in ET.tostring(pane, encoding='unicode') for pane in (polygon, text))
        assert sheet.find("view/filter/groupfilter[@level='[none:Show Manufacturer:nk]']").get('member') == 'true'
        axis_rule = sheet.find("style/style-rule[@element='axis']")
        text_axis, = [axis for axis in axis_rule.findall('encoding') if '[avg:Text Y:qk]' in axis.get('field', '')]
        assert (text_axis.get('fold'), text_axis.get('synchronized')) == ('true', 'true')
        assert axis_rule.find("format[@attr='display'][@scope='cols'][@value='false']") is not None
    assert root.find("windows/window[@maximized='true']").get('name') == original
    assert root.find("worksheets/worksheet[@name='Manufacturer Reconciliation']/table/view/filter/groupfilter[@level='[none:Show Manufacturer:nk]']").get('member') == 'true'


def verify():
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    item, = lock['extracted_data']
    source = HERE / item['file']
    assert hashlib.sha256(source.read_bytes()).hexdigest() == item['sha256']
    schema = validate_against_schema(load_workbook_root(PACKAGE))
    assert schema.schema_available and not schema.errors, schema.errors
    verify_bindings()
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
        facts, count = verify_data(hp.endpoint, source)
    return {'sha256': hashlib.sha256(PACKAGE.read_bytes()).hexdigest(), 'manufacturers': len(facts),
            'geometry_rows': count, 'top_7': [dict(name=n, sales=s, profit=p, ratio=p/s) for n, p, s in facts[:7]],
            'static': dict.fromkeys(('locked-facts', 'gauge-geometry', 'top-n-model', 'workbook-contract', 'tableau-xsd'), 'pass')}


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2, ensure_ascii=False))
