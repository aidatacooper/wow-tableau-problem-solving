"""Build the W22 Tableau workbook from the locked Superstore extract."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, TableName, Telemetry

HERE = Path(__file__).resolve().parent
DASHBOARD = '2023_05_31_WW22_Filter_Highlight'
METRICS = ('SALES', 'PROFIT', 'PROFIT RATIO', 'ORDERS')
GRAINS = {'Month': 'Monthly', 'Quarter': 'Quarterly', 'Week': 'Weekly'}
FORMATS = ('c"$"#,##0;-"$"#,##0', 'c"$"#,##0;-"$"#,##0', 'p0%', 'n#,##0')
DATE_FILTER = {'column': 'EXACTDATE(Order Date)', 'type': 'quantitative', 'context': True,
               'filter_group': 1, 'min': '#2023-01-01#', 'max': '#2026-12-31#'}
TEAL = '#14696b'
INK = '#2e2e2e'


def normalize_extract(target):
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    entry, = lock['extracted_data']
    source = HERE / entry['file']
    if hashlib.sha256(source.read_bytes()).hexdigest() != entry['sha256']:
        raise ValueError('Locked source SHA-256 does not match')
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hyper:
        with Connection(hyper.endpoint, target, CreateMode.CREATE_AND_REPLACE) as db:
            db.catalog.create_schema('Extract')
            db.catalog.attach_database(source, 'locked')
            original = TableName('locked', 'Extract', 'Extract')
            destination = TableName(target.stem, 'Extract', 'Extract')
            db.execute_command(f'''CREATE TABLE {destination} AS
                SELECT "Order ID", "Order Date", "Sales", "Profit" FROM {original}''')


def add_fields(editor):
    editor.set_date_options(start_of_week='sunday')
    editor.add_parameter('Date Granularity', datatype='string', domain_type='list',
                         default_value='Monthly', allowed_values=list(GRAINS.values()))
    editor.add_parameter('Selected Metric', datatype='string', domain_type='list',
                         default_value='PROFIT', allowed_values=list(METRICS))
    for grain, alias in GRAINS.items():
        unit = grain.lower()
        editor.add_calculated_field(f'{grain} Start', f"DATE(DATETRUNC('{unit}', [Order Date]))",
                                    datatype='date', role='dimension', field_type='ordinal')
        editor.set_field_format(f'{grain} Start', {'Month': 'dyyyy-MM', 'Quarter': 'dyyyy-"Q"q',
                                                 'Week': 'dyyyy-MM-dd'}[grain])
        editor.add_set(f'Highlight a {unit}', f'{grain} Start', members=[])
        editor.add_calculated_field(f'Show {alias}', f'[Parameters].[Date Granularity] = "{alias}"',
                                    datatype='boolean', role='dimension', field_type='nominal')
    cases = ' '.join(f'WHEN "{alias}" THEN [Highlight a {grain.lower()}]' for grain, alias in GRAINS.items())
    editor.add_calculated_field('Highlighted Period', f'CASE [Parameters].[Date Granularity] {cases} ELSE FALSE END',
                                datatype='boolean', role='dimension', field_type='nominal')
    totals = ('SUM([Sales])', 'SUM([Profit])', 'SUM([Profit])/SUM([Sales])', 'COUNTD([Order ID])')
    highlighted = ('SUM(IF [Highlighted Period] THEN [Sales] END)',
                   'SUM(IF [Highlighted Period] THEN [Profit] END)',
                   '[Highlighted Profit]/[Highlighted Sales]',
                   'COUNTD(IF [Highlighted Period] THEN [Order ID] END)')
    for metric, total, highlight, fmt in zip(METRICS, totals, highlighted, FORMATS):
        label = metric.title()
        editor.add_calculated_field(f'Total {label}', total, default_format=fmt)
        editor.add_calculated_field(f'Highlighted {label}', highlight, default_format=fmt)
        editor.add_calculated_field(f'Choose {label}', f'"{metric}"', datatype='string', role='dimension')
        editor.add_calculated_field(f'{label} Indicator', f'IF [Parameters].[Selected Metric] = "{metric}" THEN "◆ " ELSE "" END',
                                    datatype='string', role='dimension')
    cases = ' '.join(f'WHEN "{metric}" THEN [Total {metric.title()}]' for metric in METRICS)
    editor.add_calculated_field('Trend Value', f'CASE [Parameters].[Selected Metric] {cases} END', default_format='n#,##0.####')
    editor.add_calculated_field('Selected Point', 'IF ATTR([Highlighted Period]) THEN [Trend Value] END',
                                default_format='n#,##0.####')
    editor.add_calculated_field('Trend Metric', '[Parameters].[Selected Metric]', datatype='string', role='dimension')
    for field, literal in [('KPI Click Source', 'TRUE'), ('KPI Click Target', 'FALSE')]:
        editor.add_calculated_field(field, literal, datatype='boolean', role='dimension', field_type='nominal')
    formats = ('"$" + STR(ROUND([Total Sales], 2))', '"$" + STR(ROUND([Total Profit], 2))',
               'STR(ROUND(100 * [Total Profit Ratio], 2)) + "%"', 'STR([Total Orders])')
    cases = ' '.join(f'WHEN "{metric}" THEN {fmt}' for metric, fmt in zip(METRICS, formats))
    editor.add_calculated_field('Trend Tooltip Value', f'CASE [Parameters].[Selected Metric] {cases} END', datatype='string')


def add_kpis(editor):
    summary = []
    for metric in METRICS:
        label = metric.title()
        sheet = f'{label} KPI'
        total = f'AGG(Total {label})'
        highlight = f'AGG(Highlighted {label})'
        indicator = f'{label} Indicator'
        summary.extend([total, highlight])
        editor.add_worksheet(sheet)
        editor.configure_chart(sheet, 'Text', label=total, label_extra=[indicator, highlight],
                               detail=f'Choose {label}', tooltip=['KPI Click Source', 'KPI Click Target'],
                               filters=[DATE_FILTER], label_runs=[
                                   {'field': indicator, 'fontsize': 10, 'fontcolor': INK},
                                   {'text': metric, 'fontsize': 17, 'fontcolor': INK}, {'text': '\n'},
                                   {'field': total, 'fontsize': 21, 'fontcolor': '#757575'}, {'text': '\n'},
                                   {'field': highlight, 'fontsize': 16, 'fontcolor': TEAL},
                               ])
        editor.configure_worksheet_style(sheet, hide_borders=True, hide_gridlines=True, disable_tooltip=True,
                                         pane_cell_style={'text-align': 'center', 'vertical-align': 'center'})
    editor.add_worksheet('KPI Summary')
    editor.configure_chart('KPI Summary', 'Text', label=summary[0], label_extra=summary[1:],
                           filters=[DATE_FILTER], label_runs=[
                               item for metric, total, highlight in zip(METRICS, summary[::2], summary[1::2])
                               for item in ({'text': f'{metric}  '}, {'field': total},
                                            {'text': '  |  '}, {'field': highlight}, {'text': '\n'})
                           ])


def add_trends(editor):
    for grain in GRAINS:
        sheet = f'{grain} Chart'
        period = {'Month': 'MONTHTRUNC(Order Date)', 'Quarter': 'QUARTERTRUNC(Order Date)',
                  'Week': 'EXACTDATE(Week Start)'}[grain]
        tooltip_period = 'MIN(Week Start)' if grain == 'Week' else period
        editor.add_worksheet(sheet)
        editor.configure_layered_chart(
            sheet, columns=[period], rows=['AGG(Trend Value)', 'AGG(Selected Point)'],
            filters=[DATE_FILTER, {'column': f'Highlight a {grain.lower()}', 'values': [True, False]}],
            synchronized=True, fold_axes=True,
            panes=[
                {'axis': 'AGG(Trend Value)', 'mark_type': 'Line',
                 'tooltip': [tooltip_period, 'Trend Metric', 'AGG(Trend Value)', 'AGG(Trend Tooltip Value)'],
                 'mark_style': {'mark-color': '#8c837d', 'size': '1.3'}},
                {'axis': 'AGG(Selected Point)', 'mark_type': 'Circle',
                 'tooltip': [tooltip_period, 'Trend Metric', 'AGG(Trend Tooltip Value)'],
                 'mark_style': {'mark-color': TEAL, 'size': '2.0'}},
            ],
        )
        for pane in range(2):
            editor.configure_custom_tooltip(sheet, [
                {'field': tooltip_period, 'bold': True}, {'text': '\n'}, {'field': 'Trend Metric'},
                {'text': '  '}, {'field': 'AGG(Trend Tooltip Value)', 'bold': True},
            ], pane_index=pane)
        editor.configure_worksheet_style(
            sheet, hide_borders=True, hide_table_dividers=True, hide_col_field_labels=True,
            axis_style={'per_field': [
                {'field': period, 'scope': 'cols', 'class': 0, 'attr': 'title', 'value': ''},
                {'field': 'AGG(Trend Value)', 'scope': 'rows', 'class': 0, 'attr': 'title',
                 'title_parameter': 'Selected Metric'},
                {'field': 'AGG(Selected Point)', 'scope': 'rows', 'class': 0, 'attr': 'display', 'value': 'false'},
            ]},
        )


def positioned(node, x, y, w, h):
    return {**node, 'absolute': {'x': 100*x, 'y': 125*y, 'w': 100*w, 'h': 125*h}}


def text_zone(text, size, alignment='1', **extra):
    return {'type': 'text', 'runs': [{'text': text, 'font_size': size, 'font_color': INK,
                                     'font_alignment': alignment, **extra}]}


def sheet_zone(sheet):
    return {'type': 'worksheet', 'name': sheet, 'fit': 'entire', 'show_title': False}


def dashboard(editor):
    zones = [
        positioned(text_zone('#WOW2023 | WEEK 22 | Filtering & Highlighting', 20), 0, 4, 1000, 37),
        positioned({'type': 'filter', 'worksheet': 'Sales KPI', 'field': 'EXACTDATE(Order Date)',
                    'caption': 'Order Date'}, 5, 44, 324, 52),
        positioned({'type': 'paramctrl', 'parameter': 'Date Granularity', 'mode': 'compact'}, 343, 44, 305, 45),
        positioned({'type': 'empty', 'background_color': '#333333'}, 0, 96, 1000, 2),
        positioned(text_zone('CHALLENGE BY / SEAN MILLER', 10, '0'), 6, 744, 300, 28),
        positioned(text_zone('#WOW2023 | WEEK 22', 10), 310, 744, 380, 28),
        positioned(text_zone('WORKOUT WEDNESDAY', 10, '2'), 690, 744, 304, 28),
        positioned(text_zone('workout-wednesday.com/2023w22tab/', 10), 0, 772, 1000, 25),
    ]
    for index, metric in enumerate(METRICS):
        # Orders displays a third line even with an empty highlight set (COUNTD = 0).
        y, height = (100, 120) if metric == 'ORDERS' else (109, 90)
        zones.append(positioned(sheet_zone(f'{metric.title()} KPI'), 250*index, y, 247, height))
    for grain, alias in GRAINS.items():
        visibility = {'field': f'Show {alias}', 'initially_visible': grain == 'Month'}
        sheet = f'{grain} Chart'
        zones.append(positioned({**sheet_zone(sheet), 'visibility': visibility}, 5, 225, 990, 516))
        zones.append(positioned({'type': 'set_control', 'worksheet': sheet,
                                 'field': f'Highlight a {grain.lower()}', 'mode': 'dropdown',
                                 'visibility': visibility}, 684, 44, 308, 46))
    editor.add_dashboard(DASHBOARD, 1000, 800, layout={'type': 'container', 'direction': 'floating', 'children': zones})
    for metric in METRICS:
        label = metric.title()
        editor.add_dashboard_action(DASHBOARD, 'parameter', source_sheet=f'{label} KPI',
                                    source_field=f'Choose {label}', target_parameter='Selected Metric',
                                    caption=f'Show {metric.lower()}', clear_behavior='keep-current')
        editor.add_dashboard_action(DASHBOARD, 'filter', source_sheet=f'{label} KPI', target_sheet=f'{label} KPI',
                                    field_mappings={'KPI Click Source': 'KPI Click Target'},
                                    caption=f'Deselect {metric.lower()}', clear_behavior='show-all')
    editor.set_active_dashboard(DASHBOARD)


def build():
    output = HERE / 'outputs/replicated-workbook.twbx'
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='wow-w22-') as scratch:
        extract = Path(scratch) / 'Orders.hyper'
        normalize_extract(extract)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(extract), table_name='Extract')
        add_fields(editor)
        add_kpis(editor)
        add_trends(editor)
        dashboard(editor)
        print(editor.save(output, validate=False))
    return output


if __name__ == '__main__':
    print(build())
