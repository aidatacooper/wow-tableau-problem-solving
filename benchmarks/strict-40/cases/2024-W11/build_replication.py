"""Build the W11 Tableau workbook from the locked Superstore extract."""

import hashlib
import json
from collections import defaultdict
from datetime import date
from math import fsum
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs' / 'replicated-workbook.twbx'
DASH = 'Sales by State - Advanced'
VIZ = 'State Sales Trellis'
SOURCE = TableName('Extract', 'Extract')
STATUS = 'States to show'
PARAM = '[Parameters].[Parameter 1]'
QUARTER = 'QUARTERTRUNC(Quarter)'
SALES = 'SUM(Sales Modified)'
RED = 'SUM(Above Threshold Sales)'
THRESHOLD = 'MIN(Threshold)'
CURRENCY = 'c"$"#,##0.00;-"$"#,##0.00'
COLUMNS = [
    ('State', SqlType.text()), ('Quarter', SqlType.date()), ('Quarter Key', SqlType.text()),
    ('Sales Modified', SqlType.double()), ('Threshold', SqlType.double()),
    ('Above Threshold Sales', SqlType.double()), ('Above Threshold', SqlType.big_int()),
    ('Above Count', SqlType.big_int()), ('Urgency', SqlType.text()),
    ('Rank All', SqlType.big_int()), ('Rank Within Status', SqlType.big_int()),
    ('Observed', SqlType.big_int()), ('Band Start', SqlType.date()), ('Band End', SqlType.date()),
    ('Panel Caption', SqlType.text()),
]


def month_after(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, 1)


def quarterly_rows(process):
    lock = json.loads((HERE / 'inputs/source-lock.json').read_bytes())
    entry, = lock['extracted_data']
    source = HERE / entry['file']
    assert hashlib.sha256(source.read_bytes()).hexdigest() == entry['sha256']
    groups = defaultdict(lambda: defaultdict(list))
    with Connection(process.endpoint, source) as connection:
        with connection.execute_query('SELECT "State/Province", "Order Date", "Sales" FROM "Extract"."Extract" '
                                      'WHERE "Country/Region" = \'United States\'') as records:
            for state, day, sales in records:
                quarter = date(day.year, (day.month - 1) // 3 * 3 + 1, 1)
                groups[state][quarter].append(sales)
    modified = {}
    for state, quarters in groups.items():
        totals = {quarter: fsum(sales) for quarter, sales in quarters.items()}
        modified[state] = {quarter: total * 10 if total < 5000 else total for quarter, total in totals.items()}
    first = min(map(min, modified.values()))
    last = max(map(max, modified.values()))
    calendar = [month_after(first, offset) for offset in range(0, (last.year - first.year) * 12 + last.month - first.month + 1, 3)]
    thresholds = {state: 2 * fsum(values.values()) / len(values) for state, values in modified.items()}
    counts = {state: sum(sales > thresholds[state] for sales in values.values()) for state, values in modified.items()}
    urgent = {state: values[max(values)] > thresholds[state] for state, values in modified.items()}
    order = sorted(modified, key=lambda state: (-urgent[state], -counts[state], state))
    status_ranks = defaultdict(int)
    for rank, state in enumerate(order):
        flag = urgent[state]
        within = status_ranks[flag]
        status_ranks[flag] += 1
        final = max(modified[state])
        band_start, band_end = (month_after(final, -1), month_after(final, 1)) if flag else (None, None)
        for quarter in calendar:
            observed = quarter in modified[state]
            sales = modified[state].get(quarter, 0.0)
            above = observed and sales > thresholds[state]
            yield (state, quarter, f'{quarter.year}-Q{(quarter.month + 2) // 3}', sales, thresholds[state],
                   sales if above else None, int(above), counts[state], 'Urgent' if flag else 'Non-Urgent', rank,
                   within, int(observed), band_start, band_end, state if quarter == calendar[len(calendar)//2] else None)


def create_extract(path):
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        rows = list(quarterly_rows(process))
        with Connection(process.endpoint, path, CreateMode.CREATE_AND_REPLACE) as connection:
            table = TableDefinition(SOURCE, [TableDefinition.Column(name, datatype) for name, datatype in COLUMNS])
            connection.catalog.create_schema('Extract')
            connection.catalog.create_table(table)
            with Inserter(connection, table) as inserter:
                inserter.add_rows(rows)
                inserter.execute()


def add_trellis(editor):
    editor.add_parameter(STATUS, 'string', 'Urgent', domain_type='list',
                         allowed_values=['Urgent', 'Non-Urgent', 'All'], internal_name='[Parameter 1]')
    editor.add_calculated_field('Show State', f'{PARAM} = "All" OR [Urgency] = {PARAM}',
                                datatype='boolean', role='dimension', field_type='nominal')
    editor.add_calculated_field('Panel Rank', f'IF {PARAM} = "All" THEN [Rank All] ELSE [Rank Within Status] END', datatype='integer')
    for name, formula in [('Panel Row', 'INT([Panel Rank] / 3)'), ('Panel Column', '[Panel Rank] % 3')]:
        editor.add_calculated_field(name, formula, datatype='integer', role='dimension', field_type='ordinal')
    for field in ('Sales Modified', 'Threshold', 'Above Threshold Sales'):
        editor.set_field_format(field, CURRENCY)
    editor.set_field_format('Quarter', '*"Q"q "\'"yy')
    editor.add_worksheet(VIZ)
    details = [THRESHOLD, 'MIN(Band Start)', 'MAX(Band End)']
    editor.configure_layered_chart(VIZ, columns=['[Panel Column]', QUARTER],
                                   rows=['[Panel Row]', SALES, RED], synchronized=True,
                                   filters=[{'column': 'Show State', 'values': [True]}], panes=[
        {'axis': SALES, 'mark_type': 'Line', 'detail': 'State', 'detail_extra': details,
         'label': 'ATTR(Panel Caption)', 'mark_style': {'mark-color': '#898989', 'size': '1.15', 'mark-labels-show':'true',
         'mark-labels-mode':'all','mark-labels-cull':'false'}},
        {'axis': RED, 'mark_type': 'Circle', 'detail': 'State', 'detail_extra': [SALES, THRESHOLD],
         'mark_style': {'mark-color': '#c00000', 'size': '0.8'}},
    ])
    editor.configure_worksheet_style(VIZ, hide_col_field_labels=True, hide_row_field_labels=True,
                                     hide_gridlines=True, hide_zeroline=True,
                                     label_formats=[dict(field=f,attr='display',value='false') for f in ('[Panel Row]','[Panel Column]')],
                                     panes_style={1:{'datalabel_style':{'font-size':'8','color':'#383838','text-align':'center','vertical-align':'top'}}},
                                     header_formats=[{'field':'[Panel Row]','attr':'height','value':'242'}], axis_style={'per_field': [
        {'field': QUARTER, 'scope': 'cols', 'class': '0', 'attr': 'title', 'value': ''},
        {'field': SALES, 'scope': 'rows', 'class': '0', 'attr': 'title', 'value': ''},
        {'field': RED, 'scope': 'rows', 'class': '0', 'attr': 'display', 'value': 'false'},
        {'field': '[Panel Row]', 'scope': 'rows', 'class': '0', 'attr': 'display', 'value': 'false'},
        {'field': '[Panel Column]', 'scope': 'cols', 'class': '0', 'attr': 'display', 'value': 'false'},
    ]})
    editor.add_reference_line(VIZ, axis_field=SALES, value_field=THRESHOLD, formula='average', tooltip='')
    editor.configure_reference_line_style(VIZ, 'refline0', {'line-pattern-only': 'dotted', 'stroke-color': '#333333', 'stroke-size': '1'})
    editor.add_reference_band(VIZ, axis_field=QUARTER, lower_field='MIN(Band Start)', upper_field='MAX(Band End)',
                              fill_color='#f7dada')
    tooltip = [{'field': 'State', 'bold': True}, {'text': '\n'}, {'field': QUARTER},
               {'text': '\nSales: '}, {'field': SALES}, {'text': '\nThreshold: '}, {'field': THRESHOLD}]
    for pane in (0, 1):
        editor.configure_custom_tooltip(VIZ, tooltip, pane_index=pane)


def add_dashboard(editor):
    editor.add_dashboard(DASH, width=1000, height=1000, worksheet_names=[VIZ], layout={
        'type': 'container', 'direction': 'vertical', 'children': [
            {'type': 'text', 'fixed_size': 66, 'runs': [
                {'text': 'Can you filter small multiples to show lines where the LAST point is ABOVE THE THRESHOLD?', 'font_size': '15', 'bold': True, 'font_color': '#262626'}]},
            {'type': 'text', 'fixed_size': 50, 'runs': [
                {'text': 'Urgent · Last point above threshold     |     Non-Urgent · Last point at or below threshold',
                 'font_size': '12', 'font_color': '#333333'}]},
            {'type': 'paramctrl', 'parameter': STATUS, 'mode': 'compact', 'fixed_size': 48},
            {'type': 'worksheet', 'name': VIZ, 'show_title': False, 'fit': 'width'},
            {'type': 'text', 'fixed_size': 33, 'runs': [
                {'text': '#WOW2024 Week 11 · Challenge by Erica Hughes', 'font_size': '10', 'font_color': '#666666'}]},
        ],
    })
    editor.set_worksheet_hidden(VIZ)
    editor.set_active_dashboard(DASH)


def build():
    with TemporaryDirectory(prefix='w11-', dir=OUTPUT.parent) as temp:
        dataset = Path(temp) / 'State Quarters.hyper'
        create_extract(dataset)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(dataset))
        add_trellis(editor)
        add_dashboard(editor)
        editor.save(OUTPUT)
    return OUTPUT


if __name__ == '__main__':
    print(build())
