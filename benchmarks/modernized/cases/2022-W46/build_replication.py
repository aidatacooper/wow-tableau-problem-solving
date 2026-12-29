"""Build the Tableau replica from the locked order and grid tables."""

import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, SchemaName, Telemetry

CASE = Path(__file__).resolve().parent
OUTPUT = CASE / 'outputs/replicated-workbook.twbx'
DASHBOARD = 'LetsBuildAMap'
MAP, SCATTER, TREND = 'Hex Map', 'Scatter', 'Trend Line'
STATE, RATIO, MONTH = 'State/Province', 'Profit Ratio', 'EXACTDATE(Order Month)'
SALES, PROFIT = 'SUM(Sales)', 'SUM(Profit)'
BACKGROUND = '#f5f5f5'
THOUSANDS = 'n#,##0,K;-#,##0,K'
MONEY = 'c$#,##0.00;($#,##0.00)'
GRAIN = 'Record Grain'
CHALLENGE = 'https://www.workout-wednesday.com/2022w46tab/'


def make_extract(destination):
    lock = json.loads((CASE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    record, = lock['extracted_data']
    source_file = CASE / record['file']
    assert sha256(source_file.read_bytes()).hexdigest() == record['sha256']
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hyper:
        with Connection(hyper.endpoint, destination, CreateMode.CREATE_AND_REPLACE) as connection:
            catalog = connection.catalog
            catalog.attach_database(source_file, 'Locked')
            orders, tiles = sorted(catalog.get_table_names(SchemaName('Locked', 'Extract')), key=lambda table: table.name.unescaped)
            assert connection.execute_scalar_query(f'SELECT COUNT(*) - COUNT(DISTINCT "State") FROM {tiles}') == 0
            target_schema = SchemaName(destination.stem, 'Extract')
            catalog.create_schema(target_schema)
            # Keep order rows intact. Each polygon vertex carries one sixth of
            # its state-month totals, so both map layers retain the same sums.
            connection.execute_command(f'''
                CREATE TABLE {target_schema}."Extract" AS
                WITH order_rows AS (
                    SELECT o."Order Date", o."State/Province"::text AS "State/Province",
                           o."Sales", o."Profit", t."Row" AS "Tile Row", t."Column" AS "Tile Column",
                           DATE_TRUNC('month', o."Order Date")::date AS "Order Month"
                    FROM {orders} o LEFT JOIN {tiles} t ON o."State/Province" = t."State"
                    WHERE o."State/Province" IS NOT NULL AND o."State/Province" <> 'District of Columbia'
                ), monthly AS (
                    SELECT "State/Province", "Tile Row", "Tile Column", "Order Month",
                           SUM("Sales") AS "Sales", SUM("Profit") AS "Profit"
                    FROM order_rows GROUP BY 1, 2, 3, 4
                ), vertices (step, dx, dy) AS (
                    VALUES (1, 0.00, -0.57), (2, 0.42, -0.285), (3, 0.42, 0.285),
                           (4, 0.00, 0.57), (5, -0.42, 0.285), (6, -0.42, -0.285)
                )
                SELECT *, 'Order'::text AS "Record Grain", NULL::bigint AS "Vertex Order",
                       NULL::double precision AS "Plot X", NULL::double precision AS "Plot Y"
                FROM order_rows
                UNION ALL
                SELECT NULL::date, "State/Province", "Sales" / 6.0, "Profit" / 6.0, "Tile Row", "Tile Column",
                       "Order Month", 'Tile Vertex', step, "Tile Column" + dx, "Tile Row" + dy
                FROM monthly CROSS JOIN vertices
            ''')


def tooltip(editor, sheet, fields, pane_index=0):
    runs = []
    for index, (label, field) in enumerate(fields):
        runs.extend(({'text': ('\n' if index else '') + label, 'fontcolor': '#666666'}, {'field': field, 'bold': True}))
    editor.configure_custom_tooltip(sheet, runs, pane_index=pane_index)


def fixed_axis(field, scope, minimum, maximum, **options):
    return {'field': field, 'scope': scope, 'class': '0', 'range-type': 'fixed',
            'min': minimum, 'max': maximum, **options}


def sheets(editor):
    for name in (MAP, SCATTER, TREND):
        editor.add_worksheet(name)
    editor.add_calculated_field(RATIO, 'SUM([Profit]) / SUM([Sales])', internal_name='[Profit Ratio]', default_format='p0.0%')
    editor.add_calculated_field('Tile Path', '[Vertex Order]', datatype='integer',
                                role='dimension', field_type='ordinal', internal_name='[Tile Path]')
    editor.set_field_geographic_role(STATE, 'state')
    editor.set_geocoding_context(country='USA')
    for field in ('Sales', 'Profit'):
        editor.set_field_format(field, THOUSANDS)
        editor.add_calculated_field(f'{field} Amount', f'[{field}]',
                                    internal_name=f'[{field} Amount]', default_format=MONEY)

    x, y = 'AVG(Plot X)', 'AVG(Plot Y)'
    map_fields = [('State: ', STATE), ('Profit Ratio: ', RATIO),
                  ('Grid column: ', 'AVG(Tile Column)'), ('Grid row: ', 'AVG(Tile Row)')]
    order_filter = [{'column': GRAIN, 'values': ['Order']}]
    common = {'detail': STATE, 'color': RATIO}
    grid_tip = [field for _, field in map_fields[2:]]
    tile = {**common, 'tooltip': grid_tip, 'mark_type': 'Polygon', 'path': 'Tile Path',
            'mark_style': {'has-stroke': 'false', 'mark-transparency': '178'}}
    outline = {**common, 'tooltip': grid_tip, 'mark_type': 'Multipolygon', 'geometry': 'Geometry (generated)',
               'mark_style': {'size': '4.3', 'has-stroke': 'true', 'mark-transparency': '105'}}
    color = {'field': RATIO, 'palette': 'orange-blue diverging', 'center': 0}
    clean = {'hide_gridlines': True, 'hide_borders': True, 'hide_table_dividers': True}
    editor.configure_layered_chart(MAP, columns=[x], rows=[y, y],
                                   panes=[{**tile, 'axis': y}, {**outline, 'axis': y}],
                                   filters=[{'column': GRAIN, 'values': ['Tile Vertex']}])
    for index in (0, 1):
        tooltip(editor, MAP, map_fields, pane_index=index)
    editor.configure_worksheet_style(
        MAP, **clean, hide_zeroline=True, background_color=BACKGROUND, color_style=color,
        table_formats=[{'attr': 'show-null-value-warning', 'value': 'false'}],
        axis_style={'render-fold-reversed': 'true', 'tick-color': '#00000000',
                    'encodings': [fixed_axis(x, 'cols', 1, 12), fixed_axis(y, 'rows', -0.9, 9, reverse='true')],
                    'per_field': [
                        {'field': field, 'attr': 'display', 'value': 'false', 'scope': scope, 'class': axis_class}
                        for field, scope, axis_class in ((x, 'cols', '0'), (y, 'rows', '0'), (y, 'rows', '1'))
                    ]},
    )

    scatter_fields = [('State: ', STATE), ('Sales: ', 'SUM(Sales Amount)'),
                      ('Profit: ', 'SUM(Profit Amount)'), ('Profit Ratio: ', RATIO)]
    editor.configure_layered_chart(SCATTER, columns=[SALES], rows=[PROFIT], panes=[
        {**common, 'tooltip': [field for _, field in scatter_fields[1:3]],
         'mark_type': 'Circle', 'mark_style': {'size': '1.25', 'mark-transparency': '190'}},
    ], filters=order_filter)
    tooltip(editor, SCATTER, scatter_fields)
    editor.configure_worksheet_style(SCATTER, **clean, background_color=BACKGROUND, color_style=color,
                                     axis_style={'line-visibility': 'off', 'tick-color': '#00000000',
                                                 'encodings': [fixed_axis(SALES, 'cols', 0, 500000),
                                                               fixed_axis(PROFIT, 'rows', -32000, 85000)]})

    editor.configure_chart(TREND, mark_type='Line', columns=[MONTH], rows=[SALES],
                           tooltip=["MIN(Order Month)", "SUM(Sales Amount)"], filters=order_filter)
    tooltip(editor, TREND, [('Order Month: ', 'MIN(Order Month)'), ('Sales: ', 'SUM(Sales Amount)')])
    editor.configure_worksheet_style(TREND, **clean, hide_zeroline=True, background_color='#00000000',
                                     pane_mark_style={'mark-color': '#898989'},
                                     axis_style={'line-visibility': 'off', 'tick-color': '#00000000', 'per_field': [
                                         {'field': MONTH, 'attr': 'display', 'value': 'false', 'scope': 'cols', 'class': '0'},
                                     ]})


def dashboard(editor):
    def zone(kind, x, y, w, h, **options):
        return {'type': kind, 'absolute': {'x': x, 'y': y, 'w': w, 'h': h}, **options}

    def view(name, x, y, w, h, **style):
        return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire', style=style)

    def text(value, x, y, w, h, *, alignment='0', size='9', url=None):
        run = {'text': value, 'font_size': size, 'font_color': '#626262',
               'font_alignment': alignment, 'font_name': 'Tableau Medium'}
        if url:
            run['hyperlink'] = f'tabdoc:load-url url=&quot;{url}&quot;'
        return zone('text', x, y, w, h, runs=[run])

    children = [
        view(MAP, 750, 922, 98500, 90783, margin='30', **{'background-color': BACKGROUND}),
        text("Let's build a map!", 1876, 2189, 57880, 9332, size='36'),
        zone('color', 78799, 50576, 18668, 7604, worksheet=MAP, field=RATIO, pane_index=1),
        view(SCATTER, 72983, 59447, 24953, 30645, **{'background-color': BACKGROUND}),
        text('CHALLENGE BY : SEAN MILLER', 750, 91705, 32833, 3687),
        text('#WOW2022  |  WEEK 46', 33583, 91705, 32834, 3687, alignment='1'),
        text('REFERENCE : DONNA COLES', 66417, 91705, 32833, 3687, alignment='2'),
        text(CHALLENGE, 750, 95392, 98500, 3686, alignment='1', url=CHALLENGE),
        view(TREND, 1970, 70392, 56098, 21313),
    ]
    editor.add_dashboard(DASHBOARD, width=1066, height=868, worksheet_names=[MAP, SCATTER, TREND], layout={
        'type': 'container', 'direction': 'floating', 'style': {'background-color': BACKGROUND}, 'children': children,
    })
    editor.add_dashboard_action(DASHBOARD, 'highlight', source_sheets=[MAP, SCATTER], target_sheets=[MAP, SCATTER],
                                fields=[STATE], event_type='on-hover', caption='Highlight State')
    editor.add_dashboard_action(DASHBOARD, 'filter', source_sheet=TREND, target_sheets=[MAP, SCATTER],
                                fields=['Order Month'], event_type='on-hover', clear_behavior='show-all', caption='Filter from Trend')
    for name in (MAP, SCATTER, TREND):
        editor.set_worksheet_hidden(name)
    editor.set_active_dashboard(DASHBOARD)


def build(output=OUTPUT):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    previous = Path.cwd()
    with TemporaryDirectory(prefix='ww46-', dir=output.parent) as temporary:
        folder = Path(temporary)
        extract = folder / 'state-tile-orders.hyper'
        try:
            os.chdir(folder)
            make_extract(extract)
            editor = TWBEditor('')
            editor.set_hyper_connection(str(extract))
            sheets(editor)
            dashboard(editor)
            editor.save(output)
        finally:
            os.chdir(previous)
    return output


if __name__ == '__main__':
    print(build())
