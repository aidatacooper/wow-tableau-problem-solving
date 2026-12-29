"""Build the original Rank dashboard design from the locked Superstore extract."""

from calendar import month_name
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASH = 'Top and Bottom Variance'
CHART = 'Variance by State'
DATA = 'Variance Rank Detail'
USD = 'c"$"#,##0;-"$"#,##0'


def build_extract(target):
    source, = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))['extracted_data']
    raw = HERE / source['file']
    if sha256(raw.read_bytes()).hexdigest() != source['sha256']:
        raise ValueError('Original Hyper does not match source-lock.json')

    money = SqlType.numeric(18, 6)
    fields = [('State/Province', SqlType.text()), ('Month Key', SqlType.date()), ('Selected Month', SqlType.text()),
              ('Selected Month Sales', money), ('Previous Month Sales', money), ('Difference in Sales', money),
              ('Asc', SqlType.big_int()), ('Desc', SqlType.big_int())]
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(*spec) for spec in fields])
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, raw) as original:
            monthly = original.execute_list_query('''
                SELECT CAST(DATE_TRUNC('month', "Order Date") AS DATE), "State/Province",
                       SUM(CAST("Sales" AS NUMERIC(18,6)))
                FROM "Extract"."Extract"
                GROUP BY 1, 2
            ''')
        totals = {(date.fromisoformat(str(month)), state): sales for month, state, sales in monthly}
        months = sorted({month for month, _ in totals}, reverse=True)
        states = sorted({state for _, state in totals})
        with Connection(process.endpoint, target, CreateMode.CREATE_AND_REPLACE) as extract:
            extract.catalog.create_schema('Extract')
            extract.catalog.create_table(table)
            with Inserter(extract, table) as insert:
                for month in months:
                    previous = date(month.year, month.month - 1, 1) if month.month > 1 else date(month.year - 1, 12, 1)
                    results = []
                    for state in states:
                        current_sales = totals.get((month, state), 0)
                        previous_sales = totals.get((previous, state), 0)
                        results.append((current_sales - previous_sales, state, current_sales, previous_sales))
                    label = f'{month_name[month.month]} {month.year}'
                    insert.add_rows((state, month, label, current_sales, previous_sales, delta, rank, len(states) + 1 - rank)
                                    for rank, (delta, state, current_sales, previous_sales) in enumerate(sorted(results), 1))
                insert.execute()


def add_views(editor):
    editor.add_parameter('Select Date', 'date', '#2021-07-01#', 'list',
                         source_field='Month Key', default_format='*mmmm yyyy')
    editor.add_parameter('Top States', 'integer', '12', 'any')
    for name, formula, datatype in [
        ('Show Date', '[Month Key] = [Select Date]', 'boolean'),
        ('Show Rank', '[Asc] <= [Top States] OR [Desc] <= [Top States]', 'boolean'),
        ('Change Direction', 'IF [Difference in Sales] > 0 THEN "Increase" ELSE "No increase" END', 'string'),
    ]:
        editor.add_calculated_field(name, formula, datatype=datatype, role='dimension', field_type='nominal',
                                    internal_name=f'[{name}]')
    for field in ('Selected Month Sales', 'Previous Month Sales', 'Difference in Sales'):
        editor.set_field_format(field, USD)
    filters = [{'column': name, 'values': [True]} for name in ('Show Date', 'Show Rank')]
    editor.add_worksheet(CHART)
    editor.configure_chart(CHART, mark_type='Bar', rows=['State/Province'],
                           columns=['Selected Month', 'SUM(Difference in Sales)'],
                           color='Change Direction', color_map={'Increase': '#59a14f', 'No increase': '#edc948'},
                           sort_descending='MIN(Desc)', tooltip=['SUM(Selected Month Sales)'], filters=filters)
    editor.configure_custom_tooltip(CHART, [
        {'field': 'State/Province', 'bold': True}, {'text': ' had sales of '},
        {'field': 'SUM(Selected Month Sales)', 'bold': True}, {'text': ' during the month of '},
        {'field': 'Selected Month', 'bold': True}, {'text': ', which is a difference of '},
        {'field': 'SUM(Difference in Sales)', 'bold': True}, {'text': ' from the previous month'},
    ])
    editor.configure_worksheet_style(CHART, hide_row_field_labels=True, hide_col_field_labels=True,
        hide_borders=True, hide_zeroline=True, hide_sort_controls=True,
        label_formats=[{'field': 'Selected Month', 'font-weight': 'bold', 'color': '#000000'},
                       {'field': 'State/Province', 'font-size': '12'}],
        axis_style={'line-visibility': 'off', 'stroke-size': '0', 'tick-color': '#00000000'},
        pane_mark_style={'mark-labels-show': 'false'})
    detail_fields = {'Exact Variance': 'Difference in Sales', 'Exact Selected Sales': 'Selected Month Sales',
                     'Exact Previous Sales': 'Previous Month Sales'}
    for name, field in detail_fields.items():
        editor.add_calculated_field(name, f'[{field}]', datatype='real', role='measure', field_type='quantitative',
                                    default_format='n#,##0.000000', internal_name=f'[{name}]')
    editor.add_worksheet(DATA)
    editor.configure_chart(DATA, mark_type='Text', rows=['State/Province'],
        measure_values=['SUM(Exact Variance)', 'MIN(Asc)', 'MIN(Desc)',
                        'SUM(Exact Selected Sales)', 'SUM(Exact Previous Sales)'],
        sort_descending='MIN(Desc)', filters=filters)


def dashboard(editor):
    def text(value, size, align=0, **attributes):
        return {'type': 'text', 'runs': [dict(text=value, font_size=size, font_color='#000000',
                                                font_alignment=align, **attributes)]}

    url = 'https://workout-wednesday.com/2024w06tab/'
    title = dict(text('Sales by State | Top & Bottom Variance | Rank Solution', 20), fixed_size=37)
    controls = {'type': 'container', 'direction': 'horizontal', 'fixed_size': 74, 'children': [
        {'type': 'paramctrl', 'parameter': 'Select Date', 'mode': 'compact', 'fixed_size': 196},
        {'type': 'paramctrl', 'parameter': 'Top States', 'mode': 'type_in', 'fixed_size': 196},
        {'type': 'empty'},
    ]}
    credits = {'type': 'container', 'direction': 'horizontal', 'fixed_size': 32, 'children': [
        text('CHALLENGE BY : Sean Miller', 11), text('#WOW2024  |  WEEK 6', 11, 1),
        text('RECREATED BY : Donna Coles', 11, 2),
    ]}
    link = dict(text(url, 11, 1, hyperlink=f'tabdoc:load-url url="{url}"'), fixed_size=32)
    link['runs'][0]['font_color'] = '#006489'
    chart = {'type': 'worksheet', 'name': CHART, 'show_title': False, 'fit': 'entire',
             'style': {'padding': 8}}
    editor.add_dashboard(DASH, width=800, height=800, worksheet_names=[CHART], layout={
        'type': 'container', 'direction': 'vertical', 'style': {'padding': 8},
        'children': [title, controls, chart, credits, link],
    })
    editor.set_worksheet_hidden(CHART)
    editor.set_active_dashboard(DASH)


def build():
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary:
        extract = Path(temporary) / 'variance.hyper'
        build_extract(extract)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(extract))
        add_views(editor)
        dashboard(editor)
        editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == '__main__':
    print(build())
