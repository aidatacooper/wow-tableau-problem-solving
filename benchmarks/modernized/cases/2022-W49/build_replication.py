"""从锁定的销售明细构建同心分群饼图。"""

from decimal import Decimal
from math import ceil, cos, pi, sin
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
SOURCE = HERE / 'inputs' / 'TEMP_10dal6z0avel4017obl6a08o3uh8.hyper'
OUTPUT = HERE / 'outputs' / 'replicated-workbook.twbx'
DASHBOARD = '2022_12_07_WW49_Pie_Chart_Map_Layers'
CHART = 'Map'
DATA = 'Segment Sales'
COLORS = {'Consumer': '#f5b800', 'Corporate': '#4461a1', 'Home Office': '#df5f50'}
CHALLENGE_URL = 'https://www.workout-wednesday.com/wow2022w49/'
WHITE = '#ffffff'
# Cloud limits pie radii on the standalone map. Keep the white spacer
# and inner pie below the cap so the outer wedges remain selectable.
OUTER_SIZE = 15.0
WHITE_SIZE = 14.3
INNER_SIZE = 13.5
LABEL_SIZE = 2.4


def zone(kind, x, y, width, height, **options):
    return {'type': kind, 'absolute': {'x': x, 'y': y, 'w': width, 'h': height}, **options}


def add_map_and_data(editor):
    editor.set_hyper_connection(str(SOURCE))
    editor.add_calculated_field('Center', 'MAKEPOINT(0, 0)', datatype='spatial',
                                role='measure', field_type='nominal')
    editor.add_calculated_field('Pct', 'SUM([Sales]) / TOTAL(SUM([Sales]))',
                                table_calc='Rows', default_format='p0.00%')
    editor.set_datasource_color_palette('Segment', COLORS)

    editor.add_worksheet(CHART)
    pie = {'mark_type': 'Pie', 'color': 'Segment', 'wedge_size': 'SUM(Sales)',
           'detail': 'Center', 'tooltip': ['ATTR(Segment)', 'SUM(Sales)', '[Pct]']}
    editor.configure_chart(
        CHART, mark_type='Map', geographic_field='Center', map_layer_mode='native',
        map_layers=[
            dict(pie, name='Outer Circle', label='Segment', mark_size_value=OUTER_SIZE),
            {'name': 'White Circle', 'mark_type': 'Circle', 'detail': 'Center',
             'mark_color': WHITE, 'mark_size_value': WHITE_SIZE, 'inert': True},
            dict(pie, name='Inner Pie', mark_size_value=INNER_SIZE,
                 has_stroke=True, stroke_color=WHITE),
            {'name': 'Labels - Inner Pie', 'mark_type': 'Pie', 'detail': ['Center', 'Segment'],
             'wedge_size': 'SUM(Sales)', 'label': 'SUM(Sales)',
             'mark_size_value': LABEL_SIZE, 'inert': True},
        ],
    )
    editor.configure_worksheet_style(
        CHART, background_color=WHITE, hide_axes=True, hide_gridlines=True,
        hide_zeroline=True, hide_borders=True, hide_table_dividers=True,
        hide_row_field_labels=True, hide_col_field_labels=True, map_style={'washout': 100},
        # 按层 ID 设置边框、透明度和数据标签。
        panes_style={
            '1': {'mark_style': {'mark-labels-cull': 'true'}},
            '3': {'mark_style': {'mark-transparency': 179}},
            '4': {'mark_style': {'mark-transparency': 0, 'mark-labels-cull': 'true'}},
        },
        cell_formats=[{'field': '[Pct]', 'attr': 'text-format', 'value': 'p0%'}],
    )
    editor.configure_custom_label(CHART, [
        {'field': 'Segment', 'fontsize': 9, 'fontcolor': '#222222'},
    ], pane_index=1)
    editor.configure_custom_label(CHART, [
        {'field': 'SUM(Sales)', 'fontsize': 8, 'fontcolor': '#222222'},
        {'text': '\n'}, {'field': '[Pct]', 'fontsize': 9, 'fontcolor': '#222222'},
    ], pane_index=4)
    for pane in (1, 3):
        editor.configure_custom_tooltip(CHART, [
            {'text': 'Segment: '}, {'field': 'ATTR(Segment)', 'bold': True},
            {'text': '\nSales: '}, {'field': 'SUM(Sales)', 'bold': True},
            {'text': '\nPct: '}, {'field': '[Pct]', 'bold': True},
        ], pane_index=pane)
    editor.set_worksheet_rich_title(CHART, [
        {'text': 'Can you build a pie chart?', 'fontsize': 15, 'fontalignment': 1, 'bold': True},
    ])

    editor.add_worksheet(DATA)
    editor.configure_chart(DATA, mark_type='Text', rows=['Segment'],
                           measure_values=['SUM(Sales)', '[Pct]'])
    editor.set_worksheet_title(DATA, DATA)
    editor.set_window_state(DATA, hidden=False)


PIE = 'Pie Geometry'
PLOT = (8, 47, 484, 366)
OUTER_RADIUS = 166.5
RING_INNER_RADIUS = 161.0
FILL_RADIUS = 156.0


def arc(start, end, radius):
    steps = ceil((end - start) * 180 / pi)
    return [(radius * sin(angle), radius * cos(angle))
            for angle in (start + (end - start) * step / steps for step in range(steps + 1))]


def geometry_rows(sales):
    total = sum(sales.values())
    start = 0.0
    rows = []
    for segment in COLORS:
        amount = sales[segment]
        share = amount / total
        end = start + 2 * pi * float(share)
        half_divider = min(pi / 1200, (end - start) / 8)
        polygons = {
            'Ring': arc(start, end, OUTER_RADIUS) + arc(start, end, RING_INNER_RADIUS)[::-1],
            'Fill': [(0, 0)] + arc(start + half_divider, end - half_divider, FILL_RADIUS),
        }
        for band, vertices in polygons.items():
            for index, (x, y) in enumerate(vertices + vertices[:1]):
                rows.append((segment, f'{band}: {segment}', f'{index:04}', '', '', x, y, None, amount, float(share)))
        midpoint = (start + end) / 2
        for kind, text, radius_x, radius_y in (
            ('Name', segment, 204, 186),
            ('Figures', f'{amount:,.0f}\n{share:.0%}', 87, 87),
        ):
            x, y = radius_x * sin(midpoint), radius_y * cos(midpoint)
            rows.append((segment, '', '', kind, text, x, None, y, amount, float(share)))
        start = end
    return rows


def build_geometry_extract(path):
    table = TableDefinition(TableName('Extract', 'Extract'), [
        TableDefinition.Column(name, datatype) for name, datatype in (
            ('Segment', SqlType.text()), ('Band', SqlType.text()), ('Vertex', SqlType.text()),
            ('Label Kind', SqlType.text()), ('Caption', SqlType.text()), ('X', SqlType.double()),
            ('Shape Y', SqlType.double()), ('Label Y', SqlType.double()),
            ('Sales', SqlType.numeric(16, 4)), ('Pct', SqlType.double()),
        )
    ])
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hyper:
        with Connection(hyper.endpoint, str(SOURCE)) as locked:
            groups = locked.execute_list_query('''
                SELECT "Segment", ROUND(SUM("Sales"), 4)
                FROM "Extract"."Extract" GROUP BY "Segment"
            ''')
        sales = {segment: Decimal(str(amount)) for segment, amount in groups}
        if sales.keys() != COLORS.keys() or any(amount <= 0 for amount in sales.values()):
            raise ValueError('Expected positive sales in each of the three source segments.')
        with Connection(hyper.endpoint, str(path), CreateMode.CREATE) as target:
            target.catalog.create_schema('Extract')
            target.catalog.create_table(table)
            with Inserter(target, table) as insert:
                insert.add_rows(geometry_rows(sales))
                insert.execute()


def tint(color):
    channels = [int(color[index:index + 2], 16) for index in (1, 3, 5)]
    return '#' + ''.join(f'{round(0.7 * channel + 0.3 * 255):02x}' for channel in channels)


def add_geometry_chart(editor, extract):
    editor.add_hyper_datasource('Sector Geometry', str(extract))
    editor.set_field_format('Sales', 'n#,##0.0000')
    editor.set_field_format('Pct', 'p0.00%')
    editor.set_datasource_color_palette('Band', {
        **{f'Ring: {segment}': color for segment, color in COLORS.items()},
        **{f'Fill: {segment}': tint(color) for segment, color in COLORS.items()},
    })
    editor.add_worksheet(PIE)
    editor.configure_layered_chart(
        PIE, columns=['AVG(X)'], rows=['AVG(Shape Y)', 'AVG(Label Y)'], hide_axes=True,
        panes=[
            {'axis': 'AVG(Shape Y)', 'mark_type': 'Polygon', 'path': 'Vertex', 'color': 'Band',
             'detail': 'Segment', 'tooltip': ['Segment', 'MIN(Sales)', 'MIN(Pct)']},
            {'axis': 'AVG(Label Y)', 'mark_type': 'Text', 'label': 'ATTR(Caption)',
             'detail': 'Segment', 'detail_extra': ['Label Kind'],
             'mark_style': {'mark-labels-show': 'true', 'mark-labels-cull': 'false'}},
        ],
    )
    editor.configure_custom_tooltip(PIE, [
        {'field': 'Segment', 'bold': True}, {'text': '\nSales  '}, {'field': 'MIN(Sales)'},
        {'text': '\nPct  '}, {'field': 'MIN(Pct)'},
    ], pane_index=0)
    editor.configure_custom_label(PIE, [
        {'field': 'ATTR(Caption)', 'fontsize': 10, 'fontcolor': '#222222', 'fontalignment': '1'},
    ], pane_index=1)
    editor.configure_worksheet_style(
        PIE, background_color=WHITE, hide_axes=True, hide_gridlines=True, hide_zeroline=True,
        hide_borders=True, hide_table_dividers=True, hide_row_field_labels=True,
        hide_col_field_labels=True, pane_formats=[{'attr': 'show-null-value-warning', 'value': 'false'}],
        axis_style={'encodings': [
            {'field': field, 'attr': 'space', 'class': '0', 'field_type': 'quantitative',
             'min': -extent / 2, 'max': extent / 2, 'range_type': 'fixed', 'scope': scope,
             'type': 'space', **options}
            for field, extent, scope, options in (
                ('AVG(X)', PLOT[2], 'cols', {}),
                ('AVG(Shape Y)', PLOT[3], 'rows', {}),
                ('AVG(Label Y)', PLOT[3], 'rows', {'fold': True, 'synchronized': True}),
            )
        ]},
    )


def add_dashboard(editor):
    footer = [
        (1600, 31000, 'CHALLENGE BY\nLUKE STANKE', '0'),
        (32600, 35600, '#WOW2022  |  WEEK 49', '1'),
        (68200, 30200, 'AUTHOR SOLUTION\nDONNA COLES', '2'),
    ]
    zones = [
        zone('text', 1600, 2900, 96800, 6600, runs=[{
            'text': 'Can you build a pie chart?', 'font_size': 15, 'font_alignment': '1', 'bold': True,
        }]),
        zone('worksheet', *(points * 200 for points in PLOT), name=PIE, show_title=False,
             style={'background_color': WHITE, 'padding': 0}),
    ]
    zones.extend(zone('text', x, 82200, width, 10895, runs=[
        {'text': title, 'font_size': 8, 'font_alignment': align},
    ]) for x, width, title, align in footer)
    zones.append(zone('text', 1600, 93095, 96800, 5305, runs=[{
        'text': CHALLENGE_URL,
        'hyperlink': f'tabdoc:load-url url=&quot;{CHALLENGE_URL}&quot;',
        'font_size': 8, 'font_alignment': '1',
    }]))
    editor.add_dashboard(DASHBOARD, width=500, height=500, layout={
        'type': 'container', 'direction': 'floating', 'children': zones,
    })
    editor.set_window_state(CHART, hidden=False, zoom_entire_view=True)
    editor.set_window_state(PIE, hidden=True, zoom_entire_view=True)
    editor.set_window_state(DASHBOARD, zoom_entire_view=True)
    editor.set_active_dashboard(DASHBOARD)


def build():
    if (HERE / 'evidence' / 'batch-ready.json').exists():
        raise RuntimeError('工作簿已冻结，请在独立副本中复跑。')
    editor = TWBEditor('')
    add_map_and_data(editor)
    with TemporaryDirectory(prefix='ww49-geometry-', dir=HERE) as temp:
        extract = Path(temp) / 'sector-geometry.hyper'
        build_geometry_extract(extract)
        add_geometry_chart(editor, extract)
        add_dashboard(editor)
        OUTPUT.parent.mkdir(exist_ok=True)
        editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == '__main__':
    print(build())
