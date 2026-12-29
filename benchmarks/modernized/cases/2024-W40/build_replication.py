"""Build the native brush dashboard using its locked orders extract."""
from datetime import date
from importlib.metadata import version
from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASH = 'Brush Filter'
BAR = 'Bar Chart'
LINE = 'Line Chart'
MONTH = 'MONTHTRUNC(Order Date Month)'
DAY = 'EXACTDATE(Order Date)'
SALES = 'SUM(Monthly Sales)'
TOP = 'MIN(Max Monthly Sales)'
DAILY = 'SUM(Selected Sales)'
ORANGE = '#f28e2b'


def build():
    if version('cwtwb') != '0.29.0a4':
        raise RuntimeError('Build with the recorded cwtwb 0.29.0a4 baseline')
    editor = TWBEditor('')
    editor.set_hyper_connection(str(HERE / 'inputs/TEMP_12mq0k91tlloxi1brb89w1l8uwok.hyper'))
    editor.add_calculated_field('Order Date Month', "DATE(DATETRUNC('month', [Order Date]))",
                                datatype='date', role='dimension', field_type='ordinal')
    editor.add_set('Order Date Month Set', 'Order Date Month',
                   members=[date(2022, month, 1) for month in range(9, 13)])
    for field, formula, fmt in [
        ('Monthly Sales', '[Sales]', 'n"$"#,##0,K'),
        ('Max Monthly Sales', '{MAX({FIXED [Order Date Month]: SUM([Sales])})}', 'n#,##0.000'),
        ('Selected Sales', '[Sales]', 'n"$"#,##0,.00K'),
    ]:
        editor.add_calculated_field(field, formula, datatype='real', default_format=fmt)
    for field, formula in [('True', 'TRUE'), ('False', 'FALSE'), ('In Selection', '[Order Date Month Set]')]:
        editor.add_calculated_field(field, formula, datatype='boolean', role='dimension', field_type='nominal')
    for field, formula in [
        ('Min Date', '{MIN(IF [Order Date Month Set] THEN [Order Date Month] END)}'),
        ('Max Date', "DATE(DATEADD('day', -1, DATEADD('month', 1, {MAX(IF [Order Date Month Set] THEN [Order Date Month] END)})))"),
    ]:
        editor.add_calculated_field(field, formula, datatype='date', role='dimension',
                                    field_type='ordinal', default_format='*m/d/yyyy')
    editor.add_worksheet(BAR)
    editor.add_worksheet(LINE)
    details = ['EXACTDATE(Order Date Month)', 'True', 'False']
    editor.configure_layered_chart(
        BAR, columns=[MONTH], rows=[SALES, TOP], axis_shelf='rows', synchronized=True, fold_axes=True,
        panes=[
            {'axis': SALES, 'mark_type': 'Bar', 'detail_extra': details, 'color': 'Order Date Month Set',
             'color_map': {'In': ORANGE, 'Out': '#c9c9c9'},
             'mark_style': {'size': '1', 'has-stroke': 'true', 'stroke-color': '#777777'}},
            {'axis': TOP, 'mark_type': 'Bar', 'detail_extra': details, 'color': 'Order Date Month Set',
             'color_map': {'In': ORANGE, 'Out': '#c9c9c9'},
             'mark_style': {'size': '1', 'has-stroke': 'false', 'mark-transparency': '65'}},
        ],
    )
    editor.configure_worksheet_style(BAR, hide_table_dividers=True, axis_style={
        'per_field': [
            {'field': MONTH, 'attr': 'title', 'scope': 'cols', 'class': '0', 'value': ''},
            {'field': TOP, 'attr': 'display', 'scope': 'rows', 'class': '0', 'value': 'false'},
        ],
        'encodings': [{'field': MONTH, 'scope': 'cols', 'class': '0', 'type': 'space', 'attr': 'space',
                       'field-type': 'quantitative', 'major-origin': '#2021-01-01 00:00:00#',
                       'major-spacing': '1.0', 'major-units': 'years'}],
    })
    for pane in range(2):
        editor.configure_custom_tooltip(BAR, [{'field': MONTH, 'bold': True}, {'text': '  |  '},
                                              {'field': SALES}], pane_index=pane)
    editor.set_worksheet_rich_title(BAR, [{'text': 'Drag to select the months to show below',
                                          'fontsize': 12, 'fontcolor': '#c74800', 'bold': True}])

    editor.configure_layered_chart(
        LINE, columns=[DAY], rows=['Region', DAILY],
        panes=[{'axis': DAILY, 'mark_type': 'Line', 'tooltip': ['MIN(Order Date)'],
                'detail_extra': ['EXACTDATE(Min Date)', 'EXACTDATE(Max Date)']}],
        filters=[{'column': 'In Selection', 'values': [True]}],
    )
    editor.configure_worksheet_style(LINE, hide_row_field_labels=True, hide_table_dividers=True,
        pane_mark_style={'size': '0.23', 'mark-color': ORANGE, 'mark-markers-mode': 'all',
                         'mark-labels-mode': 'range', 'mark-labels-range-min': 'false',
                         'mark-labels-range-field': DAILY, 'mark-labels-show': 'true'},
        pane_formats=[{'attr': 'band-size', 'scope': 'rows', 'value': '1'},
                      {'attr': 'band-color', 'scope': 'rows', 'value': '#f3f3f3'}],
        axis_style={'per_field': [
            {'field': DAY, 'attr': 'title', 'scope': 'cols', 'class': '0', 'value': ''},
            {'field': DAILY, 'attr': 'title', 'scope': 'rows', 'class': '0', 'value': 'Sales'},
        ]},
        header_formats=[{'field': DAY, 'attr': 'text-format', 'value': '*mmm dd'}],
    )
    editor.configure_custom_tooltip(LINE, [{'field': 'Region', 'bold': True}, {'text': '  |  '},
                                           {'field': 'MIN(Order Date)'}, {'text': '\nSales: '}, {'field': DAILY}])
    editor.set_worksheet_rich_title(LINE, [
        {'text': 'Daily sales from ', 'fontsize': 16, 'bold': True},
        {'text': '<EXACTDATE(Min Date)>', 'fontsize': 16, 'fontcolor': '#c74800'},
        {'text': ' to ', 'fontsize': 16, 'bold': True},
        {'text': '<EXACTDATE(Max Date)>', 'fontsize': 16, 'fontcolor': '#c74800'},
    ])

    editor.add_dashboard(DASH, width=1366, height=768, worksheet_names=[BAR, LINE],
        layout={'type': 'container', 'direction': 'floating', 'children': [
            {'type': 'text', 'text': 'Can you create a brush filter?', 'bold': True, 'font_size': 25,
             'absolute': {'x': 1000, 'y': 600, 'w': 98000, 'h': 6000}},
            {'type': 'worksheet', 'name': BAR, 'fit': 'entire',
             'absolute': {'x': 1000, 'y': 7100, 'w': 98000, 'h': 23100}},
            {'type': 'worksheet', 'name': LINE, 'fit': 'entire',
             'absolute': {'x': 1000, 'y': 32200, 'w': 98000, 'h': 62300}},
            {'type': 'text', 'text': 'Workout Wednesday 2024 · Week 40 · Challenge by Yusuke Nakanishi',
             'font_size': 10, 'absolute': {'x': 1000, 'y': 95000, 'w': 98000, 'h': 4200}},
        ]},
    )
    editor.add_dashboard_set_action(DASH, BAR, 'Order Date Month Set', event_type='on-select',
                                    caption='Select Months', clear_option='do-nothing', selection_mode='assign')
    editor.add_dashboard_action(DASH, 'filter', source_sheet=BAR, target_sheet=BAR, caption='Deselect Marks',
                                field_mappings={'True': 'False'})
    editor.initialize_dashboard_filter_action(DASH, 'Deselect Marks', {'False': [False]})
    editor.set_active_dashboard(DASH)
    editor.save(str(OUTPUT))
    return OUTPUT


if __name__ == '__main__':
    print(build())
