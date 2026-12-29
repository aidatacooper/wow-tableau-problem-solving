"""校验冻结前后的包结构，从包内 Hyper 独立复算分群指标。"""

import argparse
import csv
from dataclasses import asdict
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from importlib.metadata import version
import json
from math import cos, degrees, hypot, isclose, pi, sin
from pathlib import Path, PurePosixPath
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cwtwb
from cwtwb.validator import load_workbook_root, validate_against_schema, validate_twb
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs' / 'replicated-workbook.twbx'
DASHBOARD = '2022_12_07_WW49_Pie_Chart_Map_Layers'
EXPECTED = {
    'Consumer': (5281, Decimal('1170659.7870'), '#f5b800'),
    'Corporate': (3090, Decimal('715806.1348'), '#4461a1'),
    'Home Office': (1823, Decimal('440068.4325'), '#df5f50'),
}


def packaged_data(root):
    # acceptance: packaged-source
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf8'))['extracted_data'][0]
    paths = [PurePosixPath(name.replace('\\', '/'))
             for name in root.xpath('.//connection[@class="hyper"]/@dbname')]
    assert all(not p.is_absolute() and '..' not in p.parts and ':' not in str(p) for p in paths)
    connections = {path.name: str(path) for path in paths}
    name = Path(lock['file']).name
    assert len(paths) == 2 and set(connections) == {name, 'sector-geometry.hyper'}
    with ZipFile(OUTPUT) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        twb, = [entry for entry in names if entry.endswith('.twb')]
        assert set(names) == {twb, *connections.values()} and len(names) == 3, names
        data = archive.read(connections[name])
        geometry = archive.read(connections['sector-geometry.hyper'])
    assert len(data) == lock['bytes'] and sha256(data).hexdigest() == lock['sha256']
    assert data == (HERE / lock['file']).read_bytes()
    return name, data, geometry


def metrics(name, data):
    # acceptance: segment-metrics
    with TemporaryDirectory(prefix='ww49-', dir=HERE) as temp:
        path = Path(temp) / name
        path.write_bytes(data)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={'log_config': ''}) as hyper:
            with Connection(hyper.endpoint, str(path)) as connection:
                groups = connection.execute_list_query('''
                    SELECT "Segment", COUNT(*), COUNT("Sales"), SUM("Sales"), MIN("Sales")
                    FROM "Extract"."Extract" GROUP BY "Segment" ORDER BY "Segment"
                ''')
    assert [group[0] for group in groups] == list(EXPECTED)
    total = sum(Decimal(str(sales)).quantize(Decimal('.0001')) for _, _, _, sales, _ in groups)
    result = {}
    for segment, rows, non_null, sales, minimum in groups:
        expected_rows, expected_sales, _ = EXPECTED[segment]
        assert minimum > 0 and rows == non_null == expected_rows, segment
        assert isclose(sales, float(expected_sales), rel_tol=0, abs_tol=1e-6), segment
        amount = Decimal(str(sales)).quantize(Decimal('.0001'))
        share = amount / total
        result[segment] = {
            'rows': rows, 'sales': str(amount), 'share': float(share),
            'label': f'{(share * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)}%',
            'wedge_degrees': float(360 * share), 'minimum_sale': minimum,
        }
    assert isclose(sum(row['share'] for row in result.values()), 1)
    assert isclose(sum(row['wedge_degrees'] for row in result.values()), 360)
    return {'rows': sum(row['rows'] for row in result.values()), 'sales_total': str(total),
            'segment': result, 'null_segment_rows': 0, 'null_sales_rows': 0,
            'non_positive_sales_rows': 0, 'normalized_share_sum': 1.0}


def check_segment_tip(pane, deps, pct_ref):
    prefix = f"[{deps.get('datasource')}]."
    raw, attr = '[none:Segment:nk]', '[attr:Segment:nk]'
    instances = {ci.get('name'): ci.get('derivation')
                 for ci in deps.findall('column-instance[@column="[Segment]"]')}
    assert instances[raw] == 'None' and instances[attr] == 'Attribute'
    assert pane.find('encodings/color').get('column') == prefix + raw
    expected = [prefix + attr, prefix + '[sum:Sales:qk]', prefix + pct_ref]
    assert [item.get('column') for item in pane.findall('encodings/tooltip')] == expected
    runs = [r.text for r in pane.findall('customized-tooltip/formatted-text/run')]
    assert runs[::2] == ['Segment: ', '\nSales: ', '\nPct: ']
    assert runs[1::2] == [f'<{ref}>' for ref in expected]


def verify_chart(root):
    # acceptance: layers-and-encodings
    data_source = root.find('./datasources/datasource')
    center = data_source.find('column[@caption="Center"]')
    pct = data_source.find('column[@caption="Pct"]')
    assert center.get('datatype') == 'spatial' and center.find('calculation').get('formula') == 'MAKEPOINT(0, 0)'
    assert pct.find('calculation').get('formula') == 'SUM([Sales]) / TOTAL(SUM([Sales]))'
    palette = data_source.xpath('./style/style-rule/encoding[@attr="color"]/map')
    assert {item.findtext('bucket').strip('"'): item.get('to') for item in palette} == {
        segment: color for segment, (_, _, color) in EXPECTED.items()
    }
    sheet = root.find('./worksheets/worksheet[@name="Map"]')
    table = sheet.find('table')
    panes = table.find('panes')
    assert panes.get('customization-axis') == 'layer'
    assert table.findtext('rows').endswith('.[Latitude (generated)]')
    assert table.findtext('cols').endswith('.[Longitude (generated)]')
    assert table.findtext('cols').count('[Longitude (generated)]') == 1
    assert not table.xpath('./view/filter')
    deps = table.find('./view/datasource-dependencies')
    coordinate_ref, = deps.xpath('./column-instance[@column=$field][@derivation="Collect"]/@name', field=center.get('name'))
    pct_instance, = deps.xpath('./column-instance[@column=$field][@derivation="User"]', field=pct.get('name'))
    assert pct_instance.find('table-calc').get('ordering-type') == 'Rows'
    pct_ref = pct_instance.get('name')
    geometry = []
    for pane, mark in zip(list(panes)[1:], ['Pie', 'Circle', 'Pie', 'Pie'], strict=True):
        assert pane.find('mark').get('class') == mark
        assert any(x.endswith('.' + coordinate_ref) for x in pane.xpath('./encodings/lod/@column'))
        style = {node.get('attr'): node.get('value') for node in pane.xpath('./style/style-rule[@element="mark"]/format')}
        geometry.append(style)
        if mark == 'Pie':
            wedge, = pane.xpath('./encodings/wedge-size/@column')
            assert wedge.endswith('.[sum:Sales:qk]')
    outer, gap, inner, labels = geometry
    assert [float(layer["size"]) for layer in geometry] == [15, 14.3, 13.5, 2.4]
    assert all(float(before['size']) > float(after['size']) for before, after in zip(geometry, geometry[1:]))
    assert gap['mark-color'] == '#ffffff' and inner['stroke-color'] == '#ffffff' and inner['has-stroke'] == 'true'
    assert inner['mark-transparency'] == '179' and labels['mark-transparency'] == '0'
    assert [pane.get('inert') == 'true' for pane in list(panes)[1:]] == [False, True, False, True]
    assert outer['mark-labels-cull'] == labels['mark-labels-cull'] == 'true'
    assert outer['mark-labels-show'] == labels['mark-labels-show'] == 'true'
    # Because the raw Segment dimension splits the marks by color, each
    # mark has one Segment. ATTR on the tooltip therefore returns that member.
    for index in (1, 3):
        check_segment_tip(panes[index], deps, pct_ref)
    assert panes[1].find('./encodings/text').get('column').endswith('.[none:Segment:nk]')
    segment_run, = panes[1].xpath('./customized-label//run[@fontsize="9"]/text()')
    assert segment_run.endswith('.[none:Segment:nk]>')
    label_refs = panes[4].xpath('./encodings/text/@column')
    assert {ref.split('].', 1)[1] for ref in label_refs} == {'[sum:Sales:qk]', pct_ref}
    amount, newline, share = panes[4].xpath('./customized-label//run')
    assert amount.get('fontsize') == '8' and amount.text.endswith('.[sum:Sales:qk]>')
    assert chr(10) in newline.text
    assert share.get('fontsize') == '9' and share.text.endswith('.' + pct_ref + '>')
    assert table.xpath('./style/style-rule[@element="cell"]/format[@attr="text-format"]/@value') == ['p0%']
    assert table.xpath('./style/style-rule[@element="map"]/format[@attr="washout"]/@value') == ['100']
    table_view = root.find('./worksheets/worksheet[@name="Segment Sales"]/table')
    assert table_view.findtext('rows').endswith('.[none:Segment:nk]')
    measures = table_view.xpath('./view/filter//groupfilter[@member]/@member')
    assert len(measures) == 2 and any(pct_ref in measure for measure in measures)
    assert any('[sum:Sales:qk]' in measure for measure in measures)
    return {'worksheet': 'Map', 'selectable_pies': 2, 'inert_layers': 2,
            'text_table': 'Segment Sales', 'map_washout': 100}


def verify_geometry_chart(root):
    table = root.find('./worksheets/worksheet[@name="Pie Geometry"]/table')
    polygon, text = table.findall('./panes/pane')
    assert polygon.find('mark').get('class') == 'Polygon' and polygon.get('inert') != 'true'
    assert polygon.find('./encodings/path').get('column').endswith('.[none:Vertex:nk]')
    assert polygon.find('./encodings/color').get('column').endswith('.[none:Band:nk]')
    runs = polygon.xpath('./customized-tooltip//run/text()')
    assert all(any(run.endswith(suffix) for run in runs) for suffix in (
        '.[none:Segment:nk]>', '.[min:Sales:qk]>', '.[min:Pct:qk]>'))
    assert text.find('mark').get('class') == 'Text'
    assert text.find('./encodings/text').get('column').endswith('.[attr:Caption:nk]')
    assert text.xpath('./customized-label//run/@fontalignment') == ['1']
    assert text.find('./encodings/lod[2]').get('column').endswith('.[none:Label Kind:nk]')
    assert not table.xpath('./view/mapsources')
    extent = {}
    for axis in table.xpath('./style/style-rule[@element="axis"]/encoding[@range-type="fixed"]'):
        field = axis.get('field').split(':')[1]
        extent[field] = [float(axis.get(key)) for key in ('min', 'max')]
        if field == 'Label Y':
            assert axis.get('fold') == axis.get('synchronized') == 'true'
    assert extent == {'X': [-242, 242], 'Shape Y': [-183, 183], 'Label Y': [-183, 183]}
    assert table.xpath('./style/style-rule[@element="pane"]/format[@attr="show-null-value-warning"]/@value') == ['false']
    dashboard = root.find(f'./dashboards/dashboard[@name="{DASHBOARD}"]')
    size = dashboard.find('size').attrib
    assert all(size[key] == '500' for key in ('maxheight', 'minheight', 'maxwidth', 'minwidth'))
    zone, = dashboard.xpath('./zones//zone[@name="Pie Geometry"]')
    plot = [int(zone.get(key)) / 200 for key in ('x', 'y', 'w', 'h')]
    assert plot == [8, 47, 484, 366]
    assert zone.xpath('./zone-style/format[@attr="background-color"]/@value') == ['#ffffff']
    assert zone.xpath('./zone-style/format[@attr="padding"]/@value') == ['0']
    assert dashboard.xpath('./zones//zone//run[@hyperlink]')
    assert root.xpath(f'./windows/window[@name="{DASHBOARD}"]/viewpoints/viewpoint[@name="Pie Geometry"]/zoom/@type') == ['entire-view']
    return {'fixed_axes': extent, 'plot_points': plot, 'marks': ['Polygon', 'Text']}


def read_geometry(data):
    with TemporaryDirectory(prefix='ww49-verify-', dir=HERE) as temp:
        path = Path(temp) / 'sector-geometry.hyper'
        path.write_bytes(data)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hyper:
            with Connection(hyper.endpoint, str(path)) as connection:
                return connection.execute_list_query('''
                    SELECT * FROM "Extract"."Extract" ORDER BY "Segment", "Band", "Vertex", "Label Kind"
                ''')


def verify_geometry_data(rows, figures):
    polygons, labels = {}, {}
    assert {row[0] for row in rows} == set(EXPECTED)
    for segment, band, vertex, kind, text, x, shape_y, label_y, sales, share in rows:
        metrics = figures['segment'][segment]
        assert Decimal(metrics['sales']) == sales and isclose(metrics['share'], share, abs_tol=1e-12)
        if band:
            assert not (kind or text) and label_y is None
            assert band in (f'Fill: {segment}', f'Ring: {segment}')
            points = polygons.setdefault(band, [])
            assert vertex == f'{len(points):04}'
            points.append((x, shape_y))
        else:
            assert not vertex and shape_y is None and kind in ('Figures', 'Name')
            expected_text = segment if kind == 'Name' else f'{sales:,.0f}\n{metrics["label"]}'
            assert text == expected_text and (segment, kind) not in labels
            labels[segment, kind] = (x, label_y, text)
    start = 0
    for segment in EXPECTED:
        span = 2 * pi * figures['segment'][segment]['share']
        end = start + span
        ring = polygons[f'Ring: {segment}']
        fill = polygons[f'Fill: {segment}']
        assert ring[0] == ring[-1] and fill[0] == fill[-1] == (0, 0)
        n = (len(ring) - 1) // 2
        for vertices, radius in ((ring[:n], 166.5), (ring[n:-1], 161), (fill[1:-1], 156)):
            assert all(isclose(hypot(x, y), radius, abs_tol=1e-8) for x, y in vertices)
        for (x, y), angle in ((ring[0], start), (ring[n - 1], end), (fill[1], start + pi / 1200),
                               (fill[-2], end - pi / 1200)):
            radius = hypot(x, y)
            assert isclose(x / radius, sin(angle), abs_tol=1e-8)
            assert isclose(y / radius, cos(angle), abs_tol=1e-8)
        mid = start + span / 2
        for kind, rx, ry in (('Name', 204, 186), ('Figures', 87, 87)):
            x, y, _ = labels[segment, kind]
            assert isclose(x, rx * sin(mid), abs_tol=1e-8) and isclose(y, ry * cos(mid), abs_tol=1e-8)
        start = end
    assert len(polygons) == len(labels) == 6 and isclose(degrees(start), 360)
    ring_points = [point for name, points in polygons.items() if name.startswith('Ring: ') for point in points]
    x_values, y_values = zip(*ring_points)
    bounds = [min(x_values), min(y_values), max(x_values), max(y_values)]
    assert all(isclose(abs(edge), 166.5, abs_tol=.03) for edge in bounds)
    return polygons, labels, bounds


def preview_geometry(path, chart, polygons, labels):
    # Draw the packaged vertices on a 2× canvas to validate layout independent of Tableau.
    from PIL import Image, ImageDraw, ImageFont

    scale = 2
    image = Image.new('RGB', (500 * scale, 500 * scale), 'white')
    draw = ImageDraw.Draw(image)
    left, top, width, height = chart['plot_points']

    def pixel(x, y):
        return ((left + width / 2 + x) * scale, (top + height / 2 - y) * scale)

    def inner_color(color):
        rgb = [int(color[offset:offset + 2], 16) for offset in (1, 3, 5)]
        return tuple(round(0.7 * channel + 76.5) for channel in rgb)

    for band, points in polygons.items():
        kind, segment = band.split(': ')
        color = EXPECTED[segment][2]
        draw.polygon([pixel(*point) for point in points], fill=color if kind == 'Ring' else inner_color(color))
    label_boxes = {}
    for (segment, kind), (x, y, caption) in labels.items():
        font = ImageFont.truetype('arial.ttf', (13 if kind == 'Name' else 14) * scale)
        center = pixel(x, y)
        box = draw.multiline_textbbox(center, caption, font=font, anchor='mm', align='center', spacing=3 * scale)
        assert box[0] > left * scale and box[2] < (left + width) * scale
        assert box[1] > top * scale and box[3] < (top + height) * scale
        assert all(box[2] < prior[0] or prior[2] < box[0] or box[3] < prior[1] or prior[3] < box[1]
                   for prior in label_boxes.values()), (segment, kind, box)
        if kind == 'Name':
            cx, cy = pixel(0, 0)
            nearest_x, nearest_y = max(box[0], min(cx, box[2])), max(box[1], min(cy, box[3]))
            assert hypot(nearest_x - cx, nearest_y - cy) > 166.5 * scale, (segment, box)
        label_boxes[f'{segment}/{kind}'] = list(box)
        draw.multiline_text(center, caption, fill='#222222', font=font, anchor='mm', align='center', spacing=3 * scale)
    draw.text((500, 65), 'Can you build a pie chart?', fill='#222222',
              font=ImageFont.truetype('arialbd.ttf', 32), anchor='mm')
    font = ImageFont.truetype('arial.ttf', 18)
    draw.text((24, 853), 'CHALLENGE BY\nLUKE STANKE', fill='#454545', font=font)
    draw.text((500, 879), '#WOW2022  |  WEEK 49', fill='#454545', font=font, anchor='mm')
    draw.multiline_text((976, 872), 'AUTHOR SOLUTION\nDONNA COLES', fill='#454545', font=font, anchor='rm', align='right')
    draw.text((500, 956), 'https://www.workout-wednesday.com/wow2022w49/', fill='#175473', font=font, anchor='mm')
    image.save(path)
    return label_boxes


def compare_author(path, figures):
    with path.open(encoding='utf-8-sig', newline='') as source:
        reader = csv.DictReader(source)
        assert {'Segment', 'Sales', 'Pct'} <= set(reader.fieldnames)
        seen = {}
        empty_marks = duplicates = 0
        for row in reader:
            if not row['Segment']:
                assert not row['Sales'] and not row['Pct']
                empty_marks += 1
                continue
            segment = row['Segment']
            sales = Decimal(row['Sales'].replace(',', ''))
            share = Decimal(row['Pct'].rstrip('%'))
            expected = figures['segment'][segment]
            assert sales == Decimal(expected['sales'])
            assert share == Decimal(str(expected['share'] * 100)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
            duplicates += int(segment in seen)
            seen[segment] = {'sales': str(sales), 'pct': row['Pct']}
    assert seen.keys() == figures['segment'].keys()
    return {'artifact': str(path), 'sha256': sha256(path.read_bytes()).hexdigest(),
            'same_sales_and_share': seen, 'empty_marks': empty_marks, 'duplicate_marks': duplicates}


def verify(wheel, author_summary=None, preview=None):
    root = load_workbook_root(OUTPUT)
    assert validate_twb(root) == []
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.to_text()
    name, data, spatial_data = packaged_data(root)
    figures = metrics(name, data)
    layers = verify_chart(root)
    chart = verify_geometry_chart(root)
    rows = read_geometry(spatial_data)
    polygons, labels, bounds = verify_geometry_data(rows, figures)
    chart.update(vertex_and_label_rows=len(rows), sector_bounds_points=bounds,
                 diameter_to_dashboard_width=(bounds[2] - bounds[0]) / 500,
                 embedded_geometry_sha256=sha256(spatial_data).hexdigest(),
                 renderer='Pillow geometry render from packaged Hyper' if preview else None)
    if preview:
        chart.update(preview=preview.relative_to(HERE).as_posix(),
                     label_boxes_px=preview_geometry(preview, chart, polygons, labels),
                     preview_sha256=sha256(preview.read_bytes()).hexdigest())
    runtime = {'channel': 'local-sdk', 'version': version('cwtwb'),
               'import_path': cwtwb.__file__, 'python': sys.executable, 'git_sha': None, 'dirty': None}
    assert runtime['version'] == '0.29.0a4', runtime
    if wheel is not None:
        assert wheel.name == f'cwtwb-{runtime["version"]}-py3-none-any.whl'
        with ZipFile(wheel) as archive:
            library = Path(cwtwb.__file__).parent
            files = [path for path in archive.namelist() if path.startswith('cwtwb/') and not path.endswith('/')]
            assert files and all(archive.read(path) == (library / path.split('/', 1)[1]).read_bytes() for path in files)
        runtime.update(wheel=str(wheel.resolve()), wheel_sha256=sha256(wheel.read_bytes()).hexdigest(),
                       wheel_library_files_matched=len(files))
    return {'key': '2022-W49', 'sdk': runtime,
            'artifact': OUTPUT.relative_to(HERE).as_posix(), 'sha256': sha256(OUTPUT.read_bytes()).hexdigest(),
            'embedded_hyper_sha256': sha256(data).hexdigest(), 'schema': asdict(schema),
            'metrics': figures, 'native_map': layers, 'geometry': chart,
            'reference_check': compare_author(author_summary, figures) if author_summary else None,
            'acceptance': {'packaged-source': '通过', 'segment-metrics': '通过', 'layers-and-encodings': '通过',
                           'default-layout-geometry': '通过（固定轴与包内坐标）',
                           'desktop-open': '待执行', 'cloud-default': '待执行', 'hover-and-footer': '待执行'}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel', type=Path, help='可选 PyPI wheel，用于校对 SDK 来源及计算 SHA-256')
    parser.add_argument('--author-summary', type=Path, help='可选作者仪表板 CSV，仅供验证对比')
    parser.add_argument('--preview', type=lambda value: Path(value).resolve())
    args = parser.parse_args()
    print(json.dumps(verify(args.wheel, args.author_summary, args.preview), ensure_ascii=False, indent=2))
