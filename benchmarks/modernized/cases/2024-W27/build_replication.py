"""Build the W27 dashboard from its locked Superstore extract and a blank workbook."""

from hashlib import sha256
import json
from pathlib import Path

from cwtwb import TWBEditor

CASE = Path(__file__).resolve().parent
OUTPUT = CASE / 'outputs/replicated-workbook.twbx'
DASHBOARD = '2024_07_03_WW27_Date_Filtering'
TITLE = 'Can you show YTD and PYTD, whilst also being able to change the date range and switch between Month & Week?'
WINDOW = [
    {'column': 'EXACTDATE(Date Baseline)', 'type': 'quantitative', 'filter_group': 1},
    {'column': 'Eligible Date', 'values': [True], 'filter_group': 2},
]
SALES = ['SUM(YTD Sales)', 'SUM(PYTD Sales)']
COLORS = dict(zip(SALES, ('#76b7b2', '#b07aa1')))
CURRENCY = 'n"$"#,##0;-"$"#,##0'


def add_fields(editor):
    today = '[Parameters].[Parameter 1]'
    period = '[Parameters].[Parameter 2]'
    year = '[Parameters].[Parameter 3]'
    editor.add_parameter('pToday', 'date', '#2024-07-03#', domain_type='any', internal_name='[Parameter 1]')
    editor.add_parameter('pDatePart', 'string', 'month', domain_type='list', allowed_values=['month', 'week'],
                         allowed_aliases={'month': 'Month', 'week': 'Week'}, alias='Month', internal_name='[Parameter 2]')
    editor.add_parameter('pYear', 'integer', '2024', domain_type='list', allowed_values=['2021', '2022', '2023', '2024'],
                         default_format='n0;-0', internal_name='[Parameter 3]')
    editor.add_calculated_field('Date Baseline', f'''DATE(IF YEAR([Order Date]) = {year} THEN [Order Date]
        ELSEIF YEAR([Order Date]) = {year} - 1 THEN DATEADD('year', 1, [Order Date]) END)''',
                                datatype='date', role='dimension', field_type='quantitative')
    editor.add_calculated_field('Eligible Date', f'''[Order Date] <= {today} AND
        [Date Baseline] <= IF {year} = YEAR({today}) THEN {today} ELSE MAKEDATE({year}, 12, 31) END''',
                                datatype='boolean', role='dimension', field_type='nominal')
    editor.add_calculated_field('Date to Display', f'''DATE(IF {period} = 'month' THEN DATETRUNC('month', [Date Baseline])
        ELSE DATETRUNC('week', [Date Baseline], 'sunday') END)''', datatype='date', role='dimension', field_type='quantitative')
    for name, comparison in (('YTD Sales', year), ('PYTD Sales', f'{year} - 1')):
        editor.add_calculated_field(name, f'IF YEAR([Order Date]) = {comparison} THEN [Sales] END', default_format=CURRENCY)
    editor.add_calculated_field('%Diff', '(SUM([YTD Sales]) - SUM([PYTD Sales])) / SUM([PYTD Sales])',
                                default_format='*▲0%;▼0%;0%')


def add_views(editor):
    for name in ('Chart', 'KPI', 'Prior KPI'):
        editor.add_worksheet(name)
    editor.configure_layered_chart('Chart', columns=['EXACTDATE(Date to Display)'], rows=['Multiple Values'],
                                   panes=[{'axis': 'Multiple Values', 'mark_type': 'Line', 'color': 'Measure Names',
                                           'color_map': COLORS, 'measure_values': SALES, 'tooltip': SALES}], filters=WINDOW)
    editor.configure_custom_tooltip('Chart', [
        {'field': '[Date to Display]', 'bold': True}, {'text': '\nYTD Sales: '}, {'field': SALES[0]},
        {'text': '\nPYTD Sales: '}, {'field': SALES[1]},
    ])
    editor.configure_worksheet_style('Chart', hide_borders=True, hide_col_field_labels=True, axis_style={'per_field': [
        {'field': 'EXACTDATE(Date to Display)', 'attr': 'title', 'scope': 'cols', 'class': '0', 'value': ''},
        {'field': 'Multiple Values', 'attr': 'title', 'scope': 'rows', 'class': '0', 'value': 'Sales'},
    ]})
    labels = {
        'KPI': [dict(field=SALES[0], fontsize=24, bold=True, fontcolor=COLORS[SALES[0]]),
                {'text': '\nYTD', 'fontsize': 12}],
        'Prior KPI': [dict(field='AGG(%Diff)', fontsize=21, bold=True),
                      {'text': '\n(PYTD ', 'fontsize': 12}, dict(field=SALES[1], fontsize=12),
                      {'text': ')', 'fontsize': 12}],
    }
    for name, runs in labels.items():
        fields = [run['field'] for run in runs if 'field' in run]
        editor.configure_chart(name, mark_type='Text', label=fields[0], label_extra=fields[1:],
                               label_runs=runs, filters=WINDOW)
        editor.configure_custom_tooltip(name, [
            {'text': 'YTD: '}, {'field': SALES[0]}, {'text': '\n'}, {'field': 'AGG(%Diff)'},
            {'text': ' compared to PYTD '}, {'field': SALES[1]},
            {'text': '\nFrom '}, {'field': 'MIN(Date Baseline)'}, {'text': ' to '}, {'field': 'MAX(Date Baseline)'},
        ])
        editor.configure_worksheet_style(name, hide_borders=True, hide_gridlines=True, hide_zeroline=True,
                                         pane_cell_style={'text-align': 'center', 'vertical-align': 'center'},
                                         pane_mark_style={'mark-labels-show': 'true'})


def place(kind, x, y, w, h, **attributes):
    return dict(type=kind, absolute=dict(x=x, y=y, w=w, h=h), **attributes)


def text(value, x, y, w, h, size, **attributes):
    return place('text', x, y, w, h, runs=[dict(text=value, font_size=size, **attributes)])


def sheet(name, x, y, w, h):
    return place('worksheet', x, y, w, h, name=name, fit='entire', show_title=False, style={'margin': 0})


def add_dashboard(editor):
    controls = [
        place('text', 0, 0, 23286, 100000, runs=[], style={'background-color': '#e6e6e6', 'margin': 0}),
        text('Filters', 1100, 10400, 21000, 7600, 12, font_alignment=1),
        place('paramctrl', 1100, 18125, 21000, 15800, parameter='pYear', mode='compact', caption='Select a Year of Focus'),
        place('filter', 1100, 35125, 21000, 20000, worksheet='KPI', field='EXACTDATE(Date Baseline)', values='relevant', show_slider=True),
        place('paramctrl', 1100, 55625, 21000, 16000, parameter='pDatePart', mode='compact', caption='Select a Period'),
        text('#WOW2024  |  WEEK 27\nCHALLENGE BY\nLORNA BROWN', 600, 79500, 22000, 19500, 8, font_alignment=1),
    ]
    editor.add_dashboard(DASHBOARD, width=700, height=400, worksheet_names=['Chart', 'KPI', 'Prior KPI'],
                         layout={'type': 'container', 'direction': 'floating', 'children': [
                             *controls,
                             text(TITLE, 24715, 2500, 73856, 13500, 12, font_alignment=1),
                             sheet('KPI', 24715, 16000, 36928, 30750),
                             sheet('Prior KPI', 61643, 16000, 36928, 30750),
                             sheet('Chart', 24715, 46750, 73856, 50750),
                         ]})
    for name in ('KPI', 'Prior KPI', 'Chart'):
        editor.set_worksheet_hidden(name)
    editor.set_active_dashboard(DASHBOARD)


def build():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    (entry,) = lock['extracted_data']
    source = CASE / entry['file']
    if source.stat().st_size != entry['bytes'] or sha256(source.read_bytes()).hexdigest() != entry['sha256']:
        raise ValueError('Locked extract hash mismatch')
    editor = TWBEditor('')
    editor.set_hyper_connection(str(source), table_name='Extract')
    add_fields(editor)
    add_views(editor)
    add_dashboard(editor)
    editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == '__main__':
    print(build())
