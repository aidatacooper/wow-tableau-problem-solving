"""Build a Tableau week comparison from the locked Superstore Orders extract."""
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
INPUT = HERE / 'inputs' / 'Sample _ Superstore.hyper'
OUTPUT = HERE / 'outputs' / 'replicated-workbook.twbx'
DASH = 'Weekly Sales Comparison'
VIZ = 'Viz'
DATES = 'Selected Weeks'
DATE_AXIS = 'EXACTDATE(Week of Order Date)'
TREND = 'MAX(Visible 6 Week Moving Avg)'
CONNECTOR = 'MAX(Comparison Connector)'
MONEY = 'n"$"#,##0;-"$"#,##0'
DATA_MONEY = '*$#,##0;-$#,##0'
PERCENT = '*▲0.0%;▼0.0%;0.0%'
COLORS = {'Furniture': '#307acb', 'Office Supplies': '#75239e', 'Technology': '#008e73'}
DATA_MEASURES = [
    'Weekly Sales', '6 Week Moving Avg', 'Sales to Compare', 'Start Average',
    'Comparison Average', 'Difference', 'Percent Difference', 'Label Difference', 'Label Percent',
]


def prepare_extract(path):
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, INPUT) as source:
            orders, = [t for t in source.catalog.get_table_names('Extract') if t.name.unescaped.startswith('Orders_')]
            rows = source.execute_list_query(f'''
                WITH weeks AS (
                    SELECT DISTINCT CAST(DATE_TRUNC('week', "Order Date" + INTERVAL '1 day')
                        - INTERVAL '1 day' AS DATE) AS week FROM {orders}
                ), weekly AS (
                    SELECT "Category" AS category, CAST(DATE_TRUNC('week', "Order Date" + INTERVAL '1 day')
                        - INTERVAL '1 day' AS DATE) AS week, SUM("Sales") AS sales
                    FROM {orders} GROUP BY 1, 2
                ), visible AS (
                    SELECT category, week, sales, AVG(sales) OVER (
                        PARTITION BY category ORDER BY week ROWS BETWEEN 5 PRECEDING AND CURRENT ROW
                    ) AS visible_average FROM weekly WHERE sales IS NOT NULL
                )
                SELECT category, weeks.week, visible.sales, AVG(visible.sales) OVER (
                    PARTITION BY category ORDER BY weeks.week ROWS BETWEEN 5 PRECEDING AND CURRENT ROW
                ), visible.visible_average
                FROM (SELECT DISTINCT category FROM weekly) cats CROSS JOIN weeks
                LEFT JOIN visible USING (category, week) ORDER BY 1, 2
            ''')
        with Connection(process.endpoint, path, CreateMode.CREATE_AND_REPLACE) as target:
            target.catalog.create_schema('Extract')
            table = TableDefinition(TableName('Extract', 'Extract'), [
                TableDefinition.Column('Category', SqlType.text()),
                TableDefinition.Column('Week of Order Date', SqlType.date()),
                TableDefinition.Column('Weekly Sales', SqlType.double()),
                TableDefinition.Column('6 Week Moving Avg', SqlType.double()),
                TableDefinition.Column('Visible 6 Week Moving Avg', SqlType.double()),
            ])
            target.catalog.create_table(table)
            with Inserter(target, table) as inserter:
                inserter.add_rows(rows)
                inserter.execute()


def add_fields(editor):
    for i, (field, date) in enumerate((('Start Week', '2020-12-27'), ('Comparison Week', '2021-11-07')), 1):
        parameter = f'[Parameter {i}]'
        editor.add_parameter(field, 'date', f'#{date}#', domain_type='any', internal_name=parameter)
        editor.add_calculated_field(f'{field} Marker', f'[Parameters].{parameter}', datatype='date',
                                    role='dimension', field_type='ordinal')
    week = '[Week of Order Date]'
    start, end = '[Start Week Marker]', '[Comparison Week Marker]'
    editor.add_calculated_field('Has Weekly Sales', 'NOT ISNULL([Weekly Sales])', datatype='boolean',
                                role='dimension', field_type='nominal')
    for prefix in ('', 'Visible '):
        average = f'[{prefix}6 Week Moving Avg]'
        start_value, end_value = f'[{prefix}Start Average]', f'[{prefix}Comparison Average]'
        difference, percent = f'[{prefix}Difference]', f'[{prefix}Percent Difference]'
        measures = {
            f'{prefix}Start Average': f'{{ FIXED [Category] : MAX(IF {week} = {start} THEN {average} END) }}',
            f'{prefix}Comparison Average': f'{{ FIXED [Category] : MAX(IF {week} = {end} THEN {average} END) }}',
            f'{prefix}Difference': f'{end_value} - {start_value}',
            f'{prefix}Percent Difference': f'IF {start_value} <> 0 THEN {difference} / {start_value} END',
            f'{prefix}Label Difference': f'IF {week} = {end} THEN {difference} END',
            f'{prefix}Label Percent': f'IF {week} = {end} THEN {percent} END',
        }
        money = MONEY if prefix else DATA_MONEY
        for field, formula in measures.items():
            editor.add_calculated_field(field, formula)
            editor.set_field_format(field, PERCENT if 'Percent' in field else money)
        editor.set_field_format(f'{prefix}6 Week Moving Avg', money)
    editor.add_calculated_field('Sales to Compare',
                                f'IF {week} = {start} OR {week} = {end} THEN [6 Week Moving Avg] END')
    editor.add_calculated_field('Comparison Connector', f'''
        IF NOT ISNULL([Visible Difference])
           AND {week} >= MIN({start}, {end}) AND {week} <= MAX({start}, {end}) THEN
            IF {start} = {end} THEN [Visible Start Average]
            ELSE [Visible Start Average] + [Visible Difference] * DATEDIFF('day', {start}, {week})
                 / DATEDIFF('day', {start}, {end}) END
        END
    ''')
    for field in ('Weekly Sales', 'Sales to Compare'):
        editor.set_field_format(field, DATA_MONEY)
    editor.set_field_format('Comparison Connector', MONEY)


def tooltip_value(text, field):
    return [{'text': text}, {'field': field, 'bold': True}]


def add_chart(editor):
    editor.add_worksheet(VIZ)
    series = {'color': 'Category', 'color_map': COLORS, 'tooltip': ['MIN(Week of Order Date)']}
    differences = [f'MAX(Visible {name})' for name in ('Start Average', 'Comparison Average', 'Difference', 'Percent Difference')]
    marker_dates = ['ATTR(Start Week Marker)', 'ATTR(Comparison Week Marker)']
    percent, dollars = 'MAX(Visible Label Percent)', 'MAX(Visible Label Difference)'
    editor.configure_layered_chart(VIZ, columns=[DATE_AXIS], rows=['Category', TREND, CONNECTOR],
        synchronized=True, fold_axes=True, filters=[{'column': 'Has Weekly Sales', 'values': [True]}], panes=[
            {'axis': TREND, 'mark_type': 'Line', **series,
             'mark_style': {'mark-transparency': '140', 'size': '0.9'}},
            {'axis': CONNECTOR, 'mark_type': 'Line', **series, 'detail_extra': [*differences, *marker_dates, TREND],
             'label': percent, 'labels': [dollars],
             'label_runs': [{'field': percent}, {'text': '\n'}, {'field': dollars}],
             'mark_style': {'mark-line-pattern': 'dotted', 'size': '1.35', 'mark-markers-mode': 'all',
                            'mark-labels-mode': 'all', 'mark-labels-show': 'true', 'mark-labels-cull': 'false'}},
        ])
    editor.configure_worksheet_style(VIZ, hide_row_field_labels=True, hide_col_field_labels=True,
        hide_zeroline=True, hide_sort_controls=True,
        axis_style={'per_field': [
            {'field': TREND, 'attr': 'title', 'class': '0', 'scope': 'rows', 'value': '6 Week Moving Avg'},
            {'field': DATE_AXIS, 'attr': 'title', 'class': '0', 'scope': 'cols', 'value': ' '},
            {'field': CONNECTOR, 'attr': 'display', 'class': '0', 'scope': 'rows', 'value': 'false'},
        ]},
        header_formats=[{'field': 'Category', 'attr': 'width', 'value': '108'}],
        table_formats=[{'attr': attr, 'value': value} for attr, value in (
            ('omit-on-special', 'true'), ('break-on-special', 'false'), ('show-null-value-warning', 'false'))],
        panes_style={'2': {'datalabel_style': {'color': '#262626', 'font-size': '13', 'font-weight': 'bold'}}},
    )
    for i, marker in enumerate(('Start Week', 'Comparison Week')):
        editor.add_reference_line(VIZ, axis_field=DATE_AXIS, value_field=f'ATTR({marker} Marker)',
                                  label_type='none', formula='min', probability=None)
        editor.configure_reference_line_style(VIZ, f'refline{i}', {
            'stroke-color': '#a9a9a9', 'stroke-size': 3 if i == 0 else 2, 'line-visibility': 'on',
            'line-pattern-only': 'solid' if i == 0 else 'dashed',
            'fill-above': '#00000000', 'fill-below': '#00000000',
        })
    for i in range(2):
        runs = [{'field': 'Category', 'bold': True}] + tooltip_value('\nWeek of Order Date  ', 'MIN(Week of Order Date)')
        runs += tooltip_value('\n6-week average  ', TREND)
        if i:
            for date_caption, marker, average in zip(('Start week', 'Comparison week'), marker_dates, differences[:2]):
                runs += tooltip_value(f'\n{date_caption}  ', marker) + tooltip_value('   Average  ', average)
            runs += tooltip_value('\nDifference  ', differences[2]) + tooltip_value('   ', differences[3])
        editor.configure_custom_tooltip(VIZ, runs, pane_index=i)


def add_data_view(editor):
    editor.add_worksheet('Data')
    editor.configure_chart('Data', mark_type='Text', columns=['Measure Names'],
        rows=['Category', 'DISCRETE(DAYTRUNC(Week of Order Date))'], label='Multiple Values',
        measure_values=[f'MAX({field})' for field in DATA_MEASURES])


def add_date_strip(editor):
    editor.add_worksheet(DATES)
    start, end = 'ATTR(Start Week Marker)', 'ATTR(Comparison Week Marker)'
    editor.configure_layered_chart(DATES, panes=[{
        'mark_type': 'Text', 'label': start, 'labels': [end],
        'label_runs': [{'text': 'Start Week  '}, {'field': start, 'bold': True},
                       {'text': '          Comparison Week  '}, {'field': end, 'bold': True}],
    }])
    editor.configure_worksheet_style(DATES, disable_tooltip=True, hide_borders=True,
                                     pane_datalabel_style={'font-size': '12', 'color': '#333333'})


def add_dashboard(editor):
    def text(value, height, size):
        return {'type': 'text', 'fixed_size': height, 'runs': [
            {'text': value, 'font_size': str(size), 'font_alignment': '1', 'font_color': '#333333'}]}

    editor.add_dashboard(DASH, width=800, height=800, worksheet_names=[VIZ, DATES], layout={
        'type': 'container', 'direction': 'vertical', 'children': [
            text('Can you calculate a percent difference between a range of dates?', 55, 19),
            {'type': 'worksheet', 'name': VIZ, 'show_title': False, 'fit': 'entire'},
            {'type': 'worksheet', 'name': DATES, 'show_title': False, 'fit': 'entire', 'fixed_size': 38},
            text('Click a week to set the start. Hover over a week to compare. The trend averages up to six weeks with sales.', 23, 10),
            text('Lorna Brown  ·  Inspired by Jacob Rothemund       WOW2023 | Week 25       Superstore 2023', 31, 9),
        ],
    })
    for caption, event, parameter, clear_date in (
        ('Set Start on Click', 'on-select', 'Start Week', '2020-12-27'),
        ('Set Comparison on Hover', 'on-hover', 'Comparison Week', '2021-11-07'),
    ):
        editor.add_dashboard_action(DASH, 'parameter', source_sheet=VIZ, event_type=event,
            caption=caption, source_field=DATE_AXIS, target_parameter=parameter,
            aggregation='attr', clear_behavior='keep-current', clear_value=f'd:{clear_date}')
    editor.set_worksheet_hidden(VIZ)
    editor.set_worksheet_hidden(DATES)
    editor.set_active_dashboard(DASH)


def build():
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary:
        extract = Path(temporary) / 'weekly-sales.hyper'
        prepare_extract(extract)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(extract))
        add_fields(editor)
        add_chart(editor)
        add_data_view(editor)
        add_date_strip(editor)
        add_dashboard(editor)
        editor.save(OUTPUT)
    return OUTPUT


if __name__ == '__main__':
    print(build())
