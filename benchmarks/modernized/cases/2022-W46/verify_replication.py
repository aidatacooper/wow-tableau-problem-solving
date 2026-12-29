"""用锁定源文件独立核对成品数据、文档结构和 SDK 使用边界。"""

import ast
from collections import Counter, defaultdict
from hashlib import sha256
from importlib.metadata import version
from math import fsum, isclose
from pathlib import Path
from datetime import date
import json
import sys
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from zipfile import ZipFile

import cwtwb
from cwtwb.validator import validate_workbook_file, load_workbook_root
from tableauhyperapi import Connection, HyperProcess, Telemetry


CASE = Path(__file__).resolve().parent
OUTPUT = CASE / 'outputs/replicated-workbook.twbx'
MAP, SCATTER, TREND = 'Hex Map', 'Scatter', 'Trend Line'


def hash_file(path):
    return sha256(path.read_bytes()).hexdigest()


def public_boundary():
    code = ast.parse((CASE / 'build_replication.py').read_text(encoding='utf-8'))
    constructors = [node for node in ast.walk(code) if isinstance(node, ast.Call) and
                    isinstance(node.func, ast.Name) and node.func.id == 'TWBEditor']
    assert len(constructors) == 1 and ast.literal_eval(constructors[0].args[0]) == ''
    calls = sorted({node.func.attr for node in ast.walk(code) if isinstance(node, ast.Call) and
                    isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and
                    node.func.value.id == 'editor'})
    assert all(not name.startswith('_') and callable(getattr(cwtwb.TWBEditor, name)) for name in calls)
    assert not any(isinstance(node, ast.Attribute) and node.attr.startswith('_') for node in ast.walk(code))
    assert not any(isinstance(node, ast.ImportFrom) and node.module in ('lxml', 'xml.etree', 'xml.etree.ElementTree')
                   for node in ast.walk(code))
    repo_check = '独立副本没有仓库验证器'
    validator = CASE.parent.parent / 'scripts/validate_iteration.py'
    if validator.is_file():
        from runpy import run_path

        sys.path.insert(0, str(validator.parent))
        try:
            run_path(str(validator))['validate_builder_boundary'](CASE, enforce_public_sdk=True)
            repo_check = '通过'
        finally:
            sys.path.pop(0)
    return {'repo_phase_boundary': repo_check, 'standalone_public_api_check': '通过', 'empty_constructor': True, 'public_methods': calls}


def verify_hover_fields(workbook):
    """Each optional tooltip value needs a mark binding on its own pane."""
    expected = {
        MAP: (['avg:Tile Column:qk', 'avg:Tile Row:qk'],
              ['State: ', 'Profit Ratio: ', 'Grid column: ', 'Grid row: ']),
        SCATTER: (['sum:Sales Amount:qk', 'sum:Profit Amount:qk'],
                  ['State: ', 'Sales: ', 'Profit: ', 'Profit Ratio: ']),
        TREND: (['min:Order Month:qk', 'sum:Sales Amount:qk'], ['Order Month: ', 'Sales: ']),
    }
    for name, (fields, labels) in expected.items():
        table = workbook.find(f'worksheets/worksheet[@name="{name}"]/table')
        dep, = table.findall('view/datasource-dependencies')
        prefix = f"[{dep.get('datasource')}]."
        instances = {prefix + i.get('name'): i for i in dep.findall('column-instance')}
        wanted = [f'{prefix}[{key}]' for key in fields]
        panes = table.findall('panes/pane')
        assert len(panes) == (2 if name == MAP else 1)
        for pane in panes:
            encoded = [e.get('column') for e in pane.findall('encodings/tooltip')]
            assert encoded == wanted, (name, encoded, wanted)
            runs = [e.text for e in pane.findall('customized-tooltip/formatted-text/run')]
            assert runs[0::2] == [('\n' if i else '') + s for i, s in enumerate(labels)]
            refs = list(wanted)
            if name != TREND:
                refs.insert(0, prefix + '[none:State/Province:nk]')
                refs.insert(1 if name == MAP else 3, prefix + '[usr:Profit Ratio:qk]')
            assert runs[1::2] == [f'<{r}>' for r in refs], (name, runs)
            assert set(refs) <= {e.get('column') for e in pane.findall('encodings/*')}
        for ref, key in zip(wanted, fields):
            agg, column, _ = key.split(':')
            instance = instances[ref]
            assert instance.get('derivation') == agg.title()
            assert instance.get('column') == f'[{column}]'
            if column.endswith(' Amount'):
                col = dep.find(f'column[@name="[{column}]"]')
                assert col.get('default-format') == 'c$#,##0.00;($#,##0.00)'
                assert col.find('calculation').get('formula') == f"[{column.removesuffix(' Amount')}]"


def inspect_workbook(path, extracted):
    workbook = load_workbook_root(path)
    verify_hover_fields(workbook)
    schema = validate_workbook_file(path, require_schema=True)
    assert schema.schema_available and len(schema.errors) == 0
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {'replicated-workbook.twb', 'state-tile-orders.hyper'}
        extracted.write_bytes(archive.read(extracted.name))
    assert workbook.find(f'.//connection[@dbname="{extracted.name}"]') is not None
    map_sheet, scatter, trend = [workbook.find(f'./worksheets/worksheet[@name="{name}"]/table') for name in (MAP, SCATTER, TREND)]
    assert [mark.get('class') for mark in map_sheet.findall('panes/pane/mark')] == ['Polygon', 'Multipolygon']
    assert map_sheet.find('.//geometry').get('column').endswith('.[Geometry (generated)]')
    assert map_sheet.find('.//column[@name="[State/Province]"]').get('semantic-role') == '[State].[Name]'
    assert workbook.find('.//semantic-value[@key="[Country].[Name]"]').get('value') == '"USA"'
    assert map_sheet.find('.//encoding[@attr="space"][@synchronized="true"]') is not None
    assert map_sheet.find('.//encoding[@attr="space"][@reverse="true"]').get('scope') == 'rows'
    assert map_sheet.find('.//format[@attr="show-null-value-warning"]').get('value') == 'false'
    assert len(map_sheet.findall('style/style-rule[@element="axis"]/format[@attr="display"][@value="false"]')) == 3
    polygon, outline = map_sheet.findall('panes/pane')
    assert polygon.find('encodings/path').get('column').endswith('.[none:Tile Path:ok]')
    assert polygon.find('.//format[@attr="has-stroke"]').get('value') == 'false'
    assert outline.find('encodings/path') is None
    assert polygon.find('encodings/lod').get('column') == outline.find('encodings/lod').get('column')
    assert polygon.find('encodings/color').get('column') == outline.find('encodings/color').get('column')
    assert workbook.find('./external/shapes/shape') is None
    for table, grain in ((map_sheet, 'Tile Vertex'), (scatter, 'Order'), (trend, 'Order')):
        grain_filter, = table.findall('view/filter')
        assert grain_filter.get('column').endswith('.[none:Record Grain:nk]')
        assert grain_filter.find('groupfilter').get('member') == f'"{grain}"'
    for table, tooltip_count in ((map_sheet, 2), (scatter, 1), (trend, 1)):
        assert len(table.findall('.//customized-tooltip')) == tooltip_count
    for table in (map_sheet, scatter):
        assert table.find('.//column[@name="[Profit Ratio]"]').get('default-format') == 'p0.0%'
        assert table.find('.//column[@name="[Profit Ratio]"]/calculation').get('formula') == 'SUM([Profit]) / SUM([Sales])'
        color = table.find('.//encoding[@attr="color"]')
        assert color.get('center') == '0' and color.get('palette') == 'orange-blue diverging'
    assert scatter.findtext('cols').endswith('.[sum:Sales:qk]')
    assert scatter.findtext('rows').endswith('.[sum:Profit:qk]')
    assert scatter.find('.//mark').get('class') == 'Circle'
    assert scatter.find('.//style-rule[@element="zeroline"]/format[@attr="line-visibility"][@value="off"]') is None
    for field in ('Sales', 'Profit'):
        assert workbook.find(f'./datasources/datasource/column[@name="[{field}]"]').get('default-format') == 'n#,##0,K;-#,##0,K'
    ranges = scatter.findall('style/style-rule[@element="axis"]/encoding[@range-type="fixed"]')
    assert {(axis.get('scope'), axis.get('min'), axis.get('max')) for axis in ranges} == {
        ('cols', '0', '500000'), ('rows', '-32000', '85000'),
    }
    assert trend.findtext('cols').endswith('.[none:Order Month:qk]')
    assert trend.find('.//column[@name="[Order Month]"]').get('datatype') == 'date'
    assert trend.find('.//format[@attr="mark-color"]').get('value') == '#898989'
    assert trend.find('.//format[@attr="display"][@scope="cols"]').get('value') == 'false'
    assert trend.find('.//format[@attr="display"][@scope="rows"]') is None
    assert trend.findtext('rows').endswith('.[sum:Sales:qk]')
    assert trend.find('.//mark').get('class') == 'Line'
    dashboard = workbook.find('./dashboards/dashboard[@name="LetsBuildAMap"]')
    assert dashboard.find('size').get('maxwidth') == '1066' and dashboard.find('size').get('maxheight') == '868'
    zones = dashboard.findall('.//zone[@type-v2="NONE"]')
    assert [zone.get('name') for zone in zones] == [MAP, SCATTER, TREND]
    _, scatter_zone, trend_zone = zones
    assert trend_zone is trend_zone.getparent().findall('zone')[-1]
    assert int(trend_zone.get('x')) + int(trend_zone.get('w')) < int(scatter_zone.get('x'))
    assert int(trend_zone.get('y')) + int(trend_zone.get('h')) <= 91705
    assert int(trend_zone.get('y')) >= 70000
    assert dashboard.find('.//zone[@type-v2="color"][@name="Hex Map"]').get('pane-specification-id') == polygon.get('id')
    assert dashboard.find('.//zone[@type-v2="color"][@name="Hex Map"]').get('param').endswith('.[usr:Profit Ratio:qk]')
    highlight, month = workbook.findall('./actions/action')
    for action in (highlight, month):
        assert action.find('activation').get('type') == 'on-hover'
        assert action.find('activation').get('auto-clear') == 'true'
        assert action.find('command/param[@name="exclude"]').get('value') == TREND
    assert highlight.find('source/exclude-sheet').get('name') == TREND
    assert highlight.find('command/param[@name="field-captions"]').get('value') == 'State/Province'
    assert highlight.find('command').get('command') == 'tsc:brush'
    assert month.find('source').get('worksheet') == TREND
    assert month.find('command').get('command') == 'tsc:tsl-filter'
    assert '.[Order Month]~s0=<[Order Month]~na>' in unquote(month.find('link').get('expression'))
    assert month.find('command/param[@name="special-fields"]') is None
    assert month.find('command/param[@name="on-empty"]').get('value') == 'all'
    return {'schema_available': schema.schema_available, 'schema_version': schema.schema_version,
            'errors': schema.errors, 'raw_xsd_valid': schema.valid,
            'compatibility_warnings': schema.compatibility_warnings}


def harvest(connection, table):
    return connection.execute_list_query(f'SELECT * FROM {table}')


def metrics(rows):
    sales = fsum(row[2] for row in rows)
    profit = fsum(row[3] for row in rows)
    return {'rows': len(rows), 'sales': sales, 'profit': profit, 'profit_ratio': profit / sales if sales else None}


def compare(left, right):
    assert left.keys() == right.keys()
    for key, lrow in left.items():
        lm, rm = metrics(lrow), metrics(right[key])
        assert lm['rows'] == rm['rows']
        for field in ('sales', 'profit', 'profit_ratio'):
            assert isclose(lm[field], rm[field], rel_tol=1e-12, abs_tol=1e-12), (key, field)


def dimensions(rows):
    by_state, by_month, by_state_month = defaultdict(list), defaultdict(list), defaultdict(list)
    for record in rows:
        day, state = record[:2]
        year_month = f'{day.year:04d}-{day.month:02d}'
        by_state[state].append(record)
        by_month[year_month].append(record)
        by_state_month[state, year_month].append(record)
    return by_state, by_month, by_state_month


def inspect_data(extracted):
    lock = json.loads((CASE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    record, = lock['extracted_data']
    source = CASE / record['file']
    assert hash_file(source) == record['sha256'] and source.stat().st_size == record['bytes']
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hyper:
        with Connection(hyper.endpoint, source) as locked:
            tables = locked.catalog.get_table_names('Extract')
            order_table = next(t for t in tables if t.name.unescaped.startswith('Orders_'))
            tile_table = next(t for t in tables if t.name.unescaped.startswith('Sheet1_'))
            coordinates = harvest(locked, tile_table)
            orders = harvest(locked, order_table)
        with Connection(hyper.endpoint, extracted) as replica:
            all_rows = harvest(replica, '"Extract"."Extract"')
    assert {row[7] for row in all_rows} == {'Order', 'Tile Vertex'}
    raw_orders = [row for row in all_rows if row[7] == 'Order']
    assert all(row[8:] == [None, None, None] for row in raw_orders)
    assert all((row[6].year, row[6].month, row[6].day) == (row[0].year, row[0].month, 1) for row in raw_orders)
    packaged = [row[:6] for row in raw_orders]
    vertices = [row for row in all_rows if row[7] == 'Tile Vertex']
    lookup = {state: (row, column) for row, column, state, _ in coordinates}
    assert len(lookup) == len(coordinates) == 48
    assert len(set(lookup.values())) == 48
    expected = [(*row, *lookup.get(row[1], (None, None))) for row in orders if row[1] not in (None, 'District of Columbia')]
    assert Counter(expected) == Counter(map(tuple, packaged))
    states, months, state_months = dimensions(packaged)
    for left, right in zip(dimensions(expected), (states, months, state_months), strict=True):
        compare(left, right)
    assert len(packaged) == 10184 and len(states) == 58 and len(months) == 48
    assert min(months) == '2019-01' and max(months) == '2022-12'
    tile_rows = [row for row in packaged if row[4] is not None and row[5] is not None]
    assert len(tile_rows) == 9984 and {row[1] for row in tile_rows} == set(lookup)
    assert len(set(states) - set(lookup)) == 10
    ordering = sorted(states, key=lambda state: metrics(states[state])['profit_ratio'])
    assert ordering[0] == 'New Brunswick' and ordering[-1] == 'Delaware'
    assert metrics(states['Ohio'])['profit_ratio'] < 0 < metrics(states['California'])['profit_ratio']
    assert ('California', '2019-01') in state_months and ('New Brunswick', '2019-01') not in state_months
    assert metrics(state_months['California', '2019-01'])['sales'] < metrics(states['California'])['sales']
    state_totals = [metrics(rows) for rows in states.values()]
    sales_range = min(total['sales'] for total in state_totals), max(total['sales'] for total in state_totals)
    profit_range = min(total['profit'] for total in state_totals), max(total['profit'] for total in state_totals)
    assert 0 < sales_range[0] <= sales_range[1] < 500000
    assert -32000 < profit_range[0] <= profit_range[1] < 85000

    by_vertex = defaultdict(list)
    for order_date, state, sales, profit, row, column, month, _, path, x, y in vertices:
        assert order_date is None
        assert (row, column) == lookup.get(state, (None, None))
        assert month.day == 1
        by_vertex[state, f'{month.year:04d}-{month.month:02d}'].append((path, x, y, sales, profit))
    assert by_vertex.keys() == state_months.keys()
    assert len(vertices) == 6 * len(state_months)
    for key, records in by_vertex.items():
        points = sorted(records)
        assert [point[0] for point in points] == list(range(1, 7))
        baseline = metrics(state_months[key])
        for _, _, _, sales, profit in points:
            assert isclose(sales * 6, baseline['sales'], rel_tol=1e-12, abs_tol=1e-9)
            assert isclose(profit * 6, baseline['profit'], rel_tol=1e-12, abs_tol=1e-9)
        if key[0] not in lookup:
            assert all(x is None and y is None for _, x, y, _, _ in points)
            continue
        row, column = lookup[key[0]]
        xy = [(x, y) for _, x, y, _, _ in points]
        xs, ys = zip(*xy)
        assert len(set(xy)) == 6 and ys.count(min(ys)) == ys.count(max(ys)) == 1
        assert xs[0] == xs[3] == column and ys[0] == min(ys) and ys[3] == max(ys)
        assert isclose(fsum(xs) / 6, column) and isclose(fsum(ys) / 6, row, abs_tol=1e-12)
        assert 1 < min(xs) <= max(xs) < 12 and -0.9 < min(ys) <= max(ys) < 9
        assert xs[1] == xs[2] > column > xs[4] == xs[5]
        assert ys[0] < ys[1] == ys[5] < ys[2] == ys[4] < ys[3]
    visible_states = {state for (state, _), points in by_vertex.items() if points[0][1] is not None}
    assert visible_states == set(lookup)
    return {
        'locked_sha256': record['sha256'], 'packaged_hyper_sha256': hash_file(extracted),
        'all_orders': metrics(packaged), 'on_map': metrics(tile_rows), 'tiles': len(lookup),
        'state_province_count': len(states), 'month_count': len(months), 'state_month_count': len(state_months),
        'unmapped_locations': sorted(set(states) - set(lookup)),
        'range_endpoints': {state: metrics(states[state]) for state in (ordering[0], ordering[-1])},
        'sample_states': {state: metrics(states[state]) for state in ('California', 'Ohio')},
        'sample_months': {month: metrics(months[month]) for month in ('2019-01', '2022-12')},
        'sample_state_month': {'California, 2019-01': metrics(state_months['California', '2019-01'])},
        'geometry': {'visible_polygons': len(visible_states), 'vertices_per_state_month': 6, 'vertex_rows': len(vertices)},
        'scatter_data_extrema': {'sales': sales_range, 'profit': profit_range},
        'coverage': {'map_state_metrics': len(lookup), 'scatter_state_metrics': len(states), 'timeline_month_metrics': len(months)},
    }


def verify_date_tooltip(package):
    """Require exact-date marks and a matching date field, never a month part."""
    from cwtwb.validator import load_workbook_root, validate_against_schema

    root = load_workbook_root(package)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    table = root.find("worksheets/worksheet[@name='Trend Line']/table")
    panes = table.findall("panes/pane")
    assert len(panes) == 1
    data = root.findall("datasources/datasource")
    field = "Order Month"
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


def verify(path=OUTPUT):
    verify_date_tooltip(path)
    assert version('cwtwb') == cwtwb.__version__ == '0.29.0a4'
    boundary = public_boundary()
    installed = Path(cwtwb.__file__).resolve().parent
    with TemporaryDirectory(prefix='ww46-check-', dir=path.parent) as folder:
        extract = Path(folder) / 'state-tile-orders.hyper'
        schema = inspect_workbook(path, extract)
        data = inspect_data(extract)
    report = {
        'date': date.today().isoformat(), 'case': '2022-W46', 'sha256': hash_file(path),
        'sdk': {'channel': 'local-sdk', 'version': cwtwb.__version__, 'import_path': cwtwb.__file__,
                'module_sha256': hash_file(installed / '__init__.py'),
                'commit': None, 'dirty': None},
        'interpreter': sys.executable, 'isolated': bool(sys.flags.isolated),
        'schema': schema, 'boundary': boundary, 'data': data,
        'acceptance': {
            'package-schema-api': f"通过：SDK XSD errors 列表为空，兼容告警 {len(schema['compatibility_warnings'])} 项。",
            'tooltip-bindings': '两层地图、散点与折线各自核对字段实例、提示编码与提示内容，未做网页预判。',
            'map-48-tiles': '48 个格的原生多边形路径、位置和州轮廓层结构通过，实际渲染待复采。',
            'scatter-state-metrics': '58 个州省的销售、利润、利润率在包内逐一核对。',
            'trend-monthly-sales': '48 个月的销售在包内逐一核对。',
            'highlight-on-hover': '动作配置已检查，界面行为待验证。',
            'month-filter-and-reset': f'核对 {data["state_month_count"]} 个有订单的州省月份组合，动作配置已检查，界面行为待验证。',
            'desktop-cloud': '待集成方在冻结版上执行。',
        },
    }
    evidence = CASE / 'evidence' / f'render-v2-{report["sha256"][:12]}.json'
    if not evidence.exists():
        temporary = evidence.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(evidence)
    print(json.dumps({'sha256': report['sha256'], 'schema': schema, 'data': data}, ensure_ascii=False))


if __name__ == '__main__':
    verify()
