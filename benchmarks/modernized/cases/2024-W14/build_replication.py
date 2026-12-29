"""从锁定的 Hyper 三张表生成仪表几何，用公共 SDK 构建空白工作簿。"""
import hashlib
import json
from collections import defaultdict
from math import cos, pi, sin
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
PARAMETER = 'Top N'
MAIN = 'Profit Ratio Gauges'
ALT = 'Profit Ratio Gauges - Wide Trellis'
SHEETS = ('Trellis - Original', 'Trellis - Wide')
DATA = 'Manufacturer Reconciliation'
COLORS = {'Failure': '#ff0000', 'Concern': '#e39802', 'Success': '#0079fe',
          'Background': '#d3d3d3', 'Goal': '#0057b8', 'Goal label': '#0079fe'}
URL = 'https://workout-wednesday.com/2024w14tab/'
LABELS = (
    ('Manufacturer label', '[Part] = "Manufacturer"', 11),
    ('Goal label', '[Part] = "Goal"', 9),
    ('Large ratio label', '[Part] = "BAN" AND [Top N] <= 9', 18),
    ('Medium ratio label', '[Part] = "BAN" AND [Top N] > 9 AND [Top N] <= 25', 12),
    ('Small ratio label', '[Part] = "BAN" AND [Top N] > 25', 8),
)


def geometry_rows(facts, points, limits):
    goal, concern, low, high = limits
    points_by_kind = defaultdict(list)
    for kind, segment, point, angle, radius in points:
        points_by_kind[kind, segment].append((point, angle, radius))
    goal_points = points_by_kind['Actual', 'Goal']
    slit_start = min(angle for _, angle, _ in goal_points)
    slit_end = max(angle for _, angle, _ in goal_points)
    arc_points = points_by_kind['Actual', 'Actual']

    for rank, (manufacturer, profit, sales) in enumerate(facts, 1):
        ratio = profit / sales
        status = 'Success' if ratio >= goal else 'Concern' if ratio >= concern else 'Failure'
        fraction = max(0, min(1, (ratio - low) / (high - low)))
        actual_end = -pi / 2 + pi * fraction
        values = (manufacturer, rank, profit, sales, ratio, goal, status, fraction)
        for kind, segment in [('Legend', 'Failure'), ('Legend', 'Concern'), ('Legend', 'Success'), ('Actual', 'Goal')]:
            for point, angle, radius in points_by_kind[kind, segment]:
                yield (*values, f'{kind} {segment}', segment, point, radius * sin(angle), radius * cos(angle), None, None)

        # Partition the track around the target so polygon ordering cannot hide the marker.
        for band, color, low_angle, high_angle in (
            ('Actual', status, -pi / 2, actual_end),
            ('Background', 'Background', actual_end, pi / 2),
        ):
            for side, start, end in (
                ('left', low_angle, min(high_angle, slit_start)),
                ('right', max(low_angle, slit_end), high_angle),
            ):
                if end <= start:
                    continue
                for point, _, radius in arc_points:
                    step = point if point < 50 else 99 - point
                    angle = start + (end - start) * step / 49
                    yield (*values, f'{band} {side}', color, point, radius * sin(angle), radius * cos(angle), None, None)

        for segment, text, color in (
            ('Manufacturer', manufacturer, status), ('BAN', f'{ratio:.1%}', status), ('Goal', f'{goal:.0%}', 'Goal label'),
        ):
            point, angle, radius = points_by_kind['Label', segment][0]
            y = radius * cos(angle) + {'Manufacturer': .055, 'BAN': .076, 'Goal': .045}[segment]
            yield (*values, segment, color, point, radius * sin(angle), None, y, text)


def build_extract(output):
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    item, = lock['extracted_data']
    source = HERE / item['file']
    if hashlib.sha256(source.read_bytes()).hexdigest() != item['sha256']:
        raise ValueError('锁定的数据 SHA-256 不匹配')
    table = TableDefinition(TableName('Extract', 'Extract'), [
        TableDefinition.Column(name, datatype) for name, datatype in (
            ('Manufacturer', SqlType.text()), ('Sales Rank', SqlType.big_int()),
            ('Profit', SqlType.double()), ('Sales', SqlType.double()), ('Profit Ratio', SqlType.double()),
            ('Goal Ratio', SqlType.double()), ('Actual Status', SqlType.text()), ('Actual Sweep', SqlType.double()),
            ('Part', SqlType.text()), ('Colour', SqlType.text()), ('Vertex', SqlType.big_int()),
            ('X', SqlType.double()), ('Polygon Y', SqlType.double()), ('Text Y', SqlType.double()), ('Gauge Label', SqlType.text()),
        )
    ])
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
        with Connection(hp.endpoint, source) as con:
            tables = con.catalog.get_table_names('Extract')
            makers = next(t for t in tables if t.name.unescaped.startswith('Manufacturers_'))
            scaffold = next(t for t in tables if t.name.unescaped.startswith('Gauge!Points_'))
            definition = next(t for t in tables if t.name.unescaped.startswith('Gauge!Definition_'))
            facts = con.execute_list_query(
                f'SELECT "Manufacturer", SUM("Profit"), SUM("Sales") FROM {makers} GROUP BY 1 ORDER BY 3 DESC, 1 ASC')
            points = con.execute_list_query(
                f'SELECT "Point_Type", "Point_Segment_ID", "PointID", "Point_Angle_Rads", "Point_Radius" FROM {scaffold} ORDER BY 1,2,3')
            limits, = con.execute_list_query(
                f'SELECT "Gauge Success Amt", "Gauge Concern Amt", "Gauge Start Profit Ratio", "Gauge End Profit Ratio" FROM {definition}')
        with Connection(hp.endpoint, output, CreateMode.CREATE) as con:
            con.catalog.create_schema('Extract')
            con.catalog.create_table(table)
            with Inserter(con, table) as insert:
                insert.add_rows(geometry_rows(facts, points, limits))
                insert.execute()


def add_calculations(editor):
    editor.add_parameter(PARAMETER, datatype='integer', default_value='7', min_value='5', max_value='81',
                         granularity='1', internal_name='[Parameter 1]')
    n = '[Top N]'
    for name, formula in {
        'Original Columns': f'INT(SQRT({n}))',
        'Wide Columns': f'INT(CEILING({n} / ROUND(SQRT({n}), 0)))',
        'Original Row': 'INT(([Sales Rank] - 1) / [Original Columns])',
        'Original Column': '([Sales Rank] - 1) % [Original Columns]',
        'Wide Row': 'INT(([Sales Rank] - 1) / [Wide Columns])',
        'Wide Column': '([Sales Rank] - 1) % [Wide Columns]',
    }.items():
        editor.add_calculated_field(name, formula, datatype='integer', role='dimension', field_type='ordinal',
                                    internal_name=f'[{name}]')
    for name, condition, _ in LABELS:
        editor.add_calculated_field(name, f'IF {condition} THEN [Gauge Label] ELSE "" END',
                                    datatype='string', role='dimension', field_type='nominal',
                                    internal_name=f'[{name}]')
    editor.add_calculated_field('Show Manufacturer', f'[Sales Rank] <= {n}', datatype='boolean', role='dimension',
                                field_type='nominal', internal_name='[Show Manufacturer]')
    editor.add_calculated_field('Vertex Path', 'RIGHT("00" + STR([Vertex]), 3)', datatype='string', role='dimension',
                                field_type='nominal', internal_name='[Vertex Path]')
    editor.set_datasource_color_palette('Colour', COLORS)
    for field in ('Profit Ratio', 'Goal Ratio', 'Actual Sweep'):
        editor.set_field_format(field, 'p0.0%')
    for field in ('Sales', 'Profit'):
        editor.set_field_format(field, 'c"$"#,##0;("$"#,##0)')


def configure_sheets(editor):
    top = {'column': 'Show Manufacturer', 'type': 'categorical', 'values': [True]}
    measures = ['MIN(Sales)', 'MIN(Profit)', 'MIN(Profit Ratio)', 'MIN(Goal Ratio)', 'MIN(Actual Sweep)']
    fields = ['Manufacturer', 'Actual Status', *measures]
    label_fields = [f'ATTR({name})' for name, _, _ in LABELS]
    label_runs = [{'field': field, 'fontsize': size}
                  for field, (_, _, size) in zip(label_fields, LABELS, strict=True)]
    for version, sheet in zip(('Original', 'Wide'), SHEETS):
        row, column = f'{version} Row', f'{version} Column'
        editor.add_worksheet(sheet)
        editor.configure_layered_chart(
            sheet, columns=[column, 'AVG(X)'], rows=[row, 'AVG(Polygon Y)', 'AVG(Text Y)'],
            synchronized=True, fold_axes=True, hide_axes=True, filters=[top],
            panes=[
                {'axis': 'AVG(Polygon Y)', 'mark_type': 'Polygon', 'path': 'Vertex Path', 'color': 'Colour',
                 'detail': 'Manufacturer', 'detail_extra': ['Part'], 'tooltip': fields},
                {'axis': 'AVG(Text Y)', 'mark_type': 'Text', 'label': 'ATTR(Gauge Label)', 'color': 'Colour',
                 'detail': 'Manufacturer', 'detail_extra': ['Part'], 'labels': label_fields, 'label_runs': label_runs,
                 'tooltip': fields, 'mark_style': {'mark-labels-show': 'true', 'mark-labels-cull': 'false'}},
            ],
        )
        for index in (0, 1):
            editor.configure_custom_tooltip(sheet, [
                {'field': 'Manufacturer', 'bold': True}, {'text': '\nProfit Ratio: '}, {'field': 'MIN(Profit Ratio)'},
                {'text': ' ('}, {'field': 'Actual Status'}, {'text': ')\nSales: '}, {'field': 'MIN(Sales)'},
                {'text': '\nProfit: '}, {'field': 'MIN(Profit)'}, {'text': '\nGoal: '}, {'field': 'MIN(Goal Ratio)'},
            ], pane_index=index)
        editor.configure_worksheet_style(
            sheet, background_color='#ffffff', hide_gridlines=True, hide_zeroline=True, hide_borders=True,
            hide_row_field_labels=True, hide_col_field_labels=True,
            label_formats=[{'field': field, 'display': 'false'} for field in (row, column)],
            table_formats=[{'attr': 'show-null-value-warning', 'value': 'false'}],
            table_dividers=[{'scope': scope, 'stroke-color': '#cccccc', 'stroke-size': '1', 'line-visibility': 'on'}
                            for scope in ('rows', 'cols')],
            axis_style={
                'encodings': [
                    {'field': 'AVG(X)', 'scope': 'cols', 'class': '0', 'range-type': 'fixed', 'min': -.70, 'max': .70},
                    {'field': 'AVG(Polygon Y)', 'scope': 'rows', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': .90},
                    # The style API replaces the existing encoding with this field/scope/class.
                    {'field': 'AVG(Text Y)', 'scope': 'rows', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': .90,
                     'fold': 'true', 'synchronized': 'true'},
                ],
                'per_field': [{'field': 'AVG(X)', 'scope': 'cols', 'attr': 'display', 'value': 'false'}],
            },
        )
        editor.set_window_state(sheet, zoom_entire_view=True)

    editor.add_worksheet(DATA)
    editor.configure_chart(DATA, mark_type='Text', rows=['Manufacturer', 'Actual Status'],
                           columns=['Measure Names'], measure_values=measures, filters=[top],
                           sort_field='Manufacturer', sort_descending='MIN(Sales)')


def add_dashboard(editor, name, sheet, version, *, target=None, caption=None):
    def zone(kind, x, y, width, height, **options):
        return {'type': kind, 'absolute': {'x': x, 'y': y, 'w': width, 'h': height}, **options}

    def text(value, x, y, width, height, size, align=0, color='#222222', **options):
        return zone('text', x, y, width, height, style={'background_color': '#f2f2f2', 'padding': 3},
                    runs=[{'text': value, 'font_size': size, 'font_alignment': str(align), 'font_color': color,
                           **options}])

    children = [
        text('Can you build a Trellis of Profit Ratio Gauges?', 600, 1200, 73500, 5600, 18, bold=True),
        zone('container', 900, 6700, 98200, 3800, direction='horizontal', children=[
            {'type': 'text', 'fixed_size': 280, 'runs': [
                {'text': 'Profit Ratio vs Goal (15%) for the top ', 'font_size': 9, 'font_alignment': 0},
                {'parameter': PARAMETER, 'font_size': 9, 'font_alignment': 0},
            ]},
            {'type': 'paramctrl', 'fixed_size': 160, 'parameter': PARAMETER, 'mode': 'slider',
             'show_title': False, 'style': {'background_color': '#f2f2f2'}},
            {'type': 'text', 'runs': [
                {'text': 'Manufacturers by Sales. Use the slider to change the count.',
                 'font_size': 9, 'font_alignment': 0},
            ]},
        ]),
        zone('worksheet', 900, 10900, 98200, 79700, name=sheet, show_title=False, fit='entire', style={'padding': 0}),
        text('CHALLENGE BY · Jack Hineman', 600, 91400, 31000, 3400, 10),
        text(f'#WOW2024  |  WEEK 14  |  {version}', 31700, 91400, 36600, 3400, 10, 1),
        text('AUTHOR REFERENCE · Donna Coles', 68400, 91400, 30700, 3400, 10, 2),
        text(URL, 600, 95600, 98500, 3900, 10, 1, '#006489', hyperlink=f'tabdoc:load-url url="{URL}"'),
    ]
    if target is not None:
        children.insert(1, zone('navigation_button', 75000, 1200, 24100, 4600,
                                target_dashboard=target, caption=caption, bold=True,
                                font_color='#ffffff', background_color='#898989'))
    editor.add_dashboard(name, width=1300, height=860, worksheet_names=[sheet], layout={
        'type': 'container', 'direction': 'floating', 'children': children, 'style': {'background_color': '#f2f2f2'},
    })


def build():
    if (HERE / 'evidence/batch-ready.json').exists():
        raise RuntimeError('工作簿已冻结，请在独立副本中复跑。')
    with TemporaryDirectory(prefix='gauge-', dir=HERE) as temp:
        extract = Path(temp) / 'gauge-geometry.hyper'
        build_extract(extract)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(extract))
        add_calculations(editor)
        configure_sheets(editor)
        add_dashboard(editor, ALT, SHEETS[1], 'V2 · Wide Trellis')
        add_dashboard(editor, MAIN, SHEETS[0], 'V1 · Dynamic Trellis', target=ALT,
                      caption="View Jack's Dynamic Trellis Version")
        add_dashboard(editor, ALT, SHEETS[1], 'V2 · Wide Trellis', target=MAIN,
                      caption='View the Original Dynamic Trellis')
        editor.set_active_dashboard(MAIN)
        editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == '__main__':
    print(build())
