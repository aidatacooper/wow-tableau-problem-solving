"""Construct the W43 dashboard with native Tableau marks and controls."""
from collections import defaultdict
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASHBOARD = 'Total and Filtered Sales'
TOTAL_CHART = 'Total Bar'
SUBCAT_CHART = 'Sub Cats'
FILTER_SUMMARY = 'Filter values'
DETAIL = 'Data'
TOTAL_DETAIL = 'Total Data'
YEAR = 'Order Date (Year)'
START, END = 'pStartDate', 'pEndDate'
START_DATE, END_DATE = '#2021-01-03#', '#2024-12-30#'
DATE_FILTER = 'Filter - Order Date'
CURRENCY = 'c"£"#,##0;-"£"#,##0'
BLUE, GRAY, INK = '#85a4d2', '#d9d9d9', '#183964'
DIMENSIONS = ['Customer Name', 'Manufacturer', 'Region', YEAR]
SELECTIONS = list(zip(DIMENSIONS, ['Selected Customers', 'Selected Manufacturers', 'Selected Regions', 'Selected Years']))
FILTERED = 'Filtered Sales'
SUMMARY = 'Selection Summary'
SUMMARY_MARK = f'AGG({SUMMARY})'


def add_sets(editor):
    for field, selection in SELECTIONS:
        initial = {'members': ['East']} if field == 'Region' else {'use_all': True}
        editor.add_set(selection, field, internal_name=f'[{selection}]', **initial)


def add_selection_fields(editor):
    membership = ' AND '.join(f'[{selection}]' for _, selection in SELECTIONS)
    editor.add_calculated_field(FILTERED, f'IF {membership} AND [{DATE_FILTER}] THEN [Sales] ELSE 0 END',
                                datatype='real', role='measure', field_type='quantitative',
                                default_format=CURRENCY, internal_name=f'[{FILTERED}]')
    for name, base in (('% of Store Sales', 'All Store Sales'), ('% Total', 'Sales per Sub Cat')):
        editor.add_calculated_field(name, f'SUM([{FILTERED}]) / MIN([{base}])', datatype='real',
                                    role='measure', field_type='quantitative', default_format='p0%',
                                    internal_name=f'[{name}]')
    lines = []
    for (field, selection), caption in zip(SELECTIONS, ['Customer', 'Manufacturer', 'Region', 'Order Year'], strict=True):
        selected = f'IF [{selection}] THEN [{field}] END'
        count = f'COUNTD({selected})'
        single = f'MIN({selected})'
        if field == YEAR:
            single = f'STR({single})'
        single_case = f'ELSEIF {count} = 1 THEN {single} ' if field in ('Region', YEAR) else ''
        lines.append(f'"{caption}: " + (IF {count} = COUNTD([{field}]) THEN "All" '
                     f'ELSEIF {count} = 0 THEN "None" {single_case}'
                     f'ELSE STR({count}) + " selected" END)')
    editor.add_calculated_field(SUMMARY, ' + CHAR(10) + '.join(lines), datatype='string',
                                role='dimension', field_type='nominal', internal_name=f'[{SUMMARY}]')


def add_fields(editor, manufacturers):
    with manufacturers.open(encoding='utf-8', newline='') as stream:
        groups = defaultdict(list)
        for member in csv.DictReader(stream):
            groups[member['Manufacturer']].append(member['Product Name'])
    editor.add_group('Manufacturer', 'Product Name', dict(groups), default_value=None,
                     internal_name='[Product Name (group)]')
    for parameter, default, agg in ((START, START_DATE, "MIN"), (END, END_DATE, "MAX")):
        anchor = f"{agg} Order Date"
        editor.add_calculated_field(anchor, f"{{ FIXED : {agg}([Order Date]) }}",
                                    datatype="date", role="dimension", field_type="ordinal",
                                    internal_name=f"[{anchor}]")
        editor.add_parameter(parameter, datatype='date', default_value=default, domain_type='range',
                             source_field='Order Date', default_value_field=anchor,
                             internal_name=f'[{parameter}]')
    editor.set_field_format('Sales', CURRENCY)
    for name, formula, datatype, role, kind, fmt in (
        (YEAR, 'YEAR([Order Date])', 'integer', 'dimension', 'ordinal', ''),
        (DATE_FILTER, f'[Order Date] >= [Parameters].[{START}] AND [Order Date] <= [Parameters].[{END}]',
         'boolean', 'dimension', 'nominal', ''),
        ('All Store Sales', '{ FIXED : SUM([Sales]) }', 'real', 'measure', 'quantitative', CURRENCY),
        ('Sales per Sub Cat', '{ FIXED [Sub-Category] : SUM([Sales]) }', 'real', 'measure', 'quantitative', CURRENCY),
    ):
        editor.add_calculated_field(name, formula, datatype=datatype, role=role, field_type=kind,
                                    default_format=fmt, internal_name=f'[{name}]')


def add_chart(editor, name, rows, total, ratio):
    sales = f'SUM({FILTERED})'
    editor.add_worksheet(name)
    editor.configure_layered_chart(name, rows=rows, columns=[total, sales], axis_shelf='columns',
        panes=[dict(axis=total, mark_type='Bar', tooltip=[ratio, SUMMARY_MARK], mark_style={'mark-color': GRAY, 'size': '1'}),
               dict(axis=sales, mark_type='Bar', tooltip=[ratio], mark_style={'mark-color': BLUE, 'size': '0.46'})],
        sort_field='Sub-Category' if rows else None, sort_descending=total if rows else None,
        sort_mode='computed' if rows else 'auto')
    editor.configure_worksheet_style(name, hide_table_dividers=True, hide_gridlines=True,
        hide_zeroline=True, hide_row_field_labels=True, axis_style={'per_field': [
            dict(field=total, scope='cols', attr='title', value='Sales (£)', **{'class': '0'}),
            dict(field=sales, scope='cols', attr='display', value='false', **{'class': '0'}),
        ]})
    editor.set_worksheet_rich_title(name, [
        dict(text='Sub-Category Sales' if rows else 'Total Sales', bold=True, fontcolor=INK, fontsize=16),
        dict(text='Æ\nFiltered sales', bold=True, fontcolor=BLUE, fontsize=10),
        dict(text=' versus ', fontsize=10), dict(text='total sales', bold=True, fontcolor='#666666', fontsize=10),
    ])
    for index, field in enumerate((total, sales)):
        editor.configure_custom_tooltip(name, [dict(text='Sales: '), dict(field=field),
            dict(text='\nProportion of Total: '), dict(field=ratio)], pane_index=index)


def add_views(editor):
    add_chart(editor, TOTAL_CHART, [], 'MIN(All Store Sales)', 'AGG(% of Store Sales)')
    add_chart(editor, SUBCAT_CHART, ['Sub-Category'], 'MIN(Sales per Sub Cat)', 'AGG(% Total)')
    for name, rows, measures in (
        (DETAIL, ['Sub-Category'], ['MIN(Sales per Sub Cat)', f'SUM({FILTERED})', 'AGG(% Total)']),
        (TOTAL_DETAIL, [], ['MIN(All Store Sales)', f'SUM({FILTERED})', 'AGG(% of Store Sales)']),
    ):
        editor.add_worksheet(name)
        editor.configure_chart(name, rows=rows, columns=['Measure Names'], mark_type='Text',
                               label='Multiple Values', measure_values=measures, tooltip=[SUMMARY_MARK],
                               sort_descending=measures[0] if rows else None)
    editor.add_worksheet(FILTER_SUMMARY)
    editor.configure_chart(FILTER_SUMMARY, mark_type='Text', label=SUMMARY_MARK)
    editor.configure_worksheet_style(FILTER_SUMMARY, background_color='#ebf0f7', disable_tooltip=True,
                                     pane_cell_style={'text-align': 'left', 'vertical-align': 'top'},
                                     pane_datalabel_style={'color-mode': 'user', 'color': INK, 'font-size': 9})
    editor.set_worksheet_rich_title(FILTER_SUMMARY, [
        dict(text='Filters', bold=True, fontsize=10, fontcolor=INK),
        dict(text=f'Æ\nOrder Date Range: <[Parameters].[{START}]> – <[Parameters].[{END}]>', fontsize=8, fontcolor=INK),
    ])


def add_dashboard(editor):
    def text(value, size, **attributes):
        return dict(type='text', runs=[dict(text=value, font_size=size, font_color=INK, **attributes)])

    rail = [dict(text('SUPERSTORE', 18, bold=True, font_alignment=1), fixed_size=78),
            dict(text('Click a filter to alter the view', 10), fixed_size=52)]
    rail += [dict(type='set_control', worksheet=TOTAL_CHART, field=selection, mode='checkdropdown',
                  caption=field, show_apply=True, fixed_size=56) for field, selection in SELECTIONS]
    rail += [dict(type='paramctrl', parameter=parameter, caption=caption, mode='slider', fixed_size=60)
             for parameter, caption in ((START, 'Start Date'), (END, 'End Date'))]
    rail.append(dict(type='worksheet', name=FILTER_SUMMARY, fit='entire', show_title=True, weight=1))
    left = [dict(type='worksheet', name=TOTAL_CHART, fit='entire', show_title=True, fixed_size=213),
            dict(type='worksheet', name=SUBCAT_CHART, fit='entire', show_title=True, weight=1),
            dict(type='container', direction='horizontal', fixed_size=30, children=[
                text('CHALLENGE BY: Hannah Bartholomew', 8), text('#WOW2024 | WEEK 43', 8, font_alignment=1),
                text('REFERENCE: Donna Coles', 8, font_alignment=2)])]
    editor.add_dashboard(DASHBOARD, width=1000, height=800,
        worksheet_names=[TOTAL_CHART, SUBCAT_CHART, FILTER_SUMMARY], layout={
            'type': 'container', 'direction': 'horizontal', 'style': {'padding': 18, 'background-color': '#ffffff'},
            'children': [dict(type='container', direction='vertical', children=left, weight=1),
                         dict(type='container', direction='vertical', children=rail, fixed_size=204,
                              style={'background-color': '#ebf0f7', 'padding': 7})],
        })
    editor.set_active_dashboard(DASHBOARD)


def build():
    if (HERE / 'evidence/batch-ready.json').exists():
        raise FileExistsError('Rebuild in an isolated case directory without the freeze receipt.')
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text('utf-8'))
    for record in [*lock['extracted_data'], *lock['derived_data']]:
        data = (HERE / record['file']).read_bytes()
        if (len(data), sha256(data).hexdigest()) != (record['bytes'], record['sha256']):
            raise ValueError(f"Input differs from lock: {record['file']}")
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary:
        previous = Path.cwd()
        try:
            os.chdir(temporary)
            editor = TWBEditor('')
            editor.set_hyper_connection(str(HERE / 'inputs/Sample - Superstore.hyper'),
                                        table_name='Orders_ECFCA1FB690A41FE803BC071773BA862')
            editor.field_registry.allow_unknown_fields = False
            add_fields(editor, HERE / 'inputs/manufacturers.csv')
            add_selection_fields(editor)
            add_views(editor)
            # Register the sets after the selection calculations.
            # Register native sets after the views so only the datasource owns
            # their definitions. Their explicit identifiers match the formulas.
            add_sets(editor)
            add_dashboard(editor)
            editor.save(OUTPUT)
        finally:
            os.chdir(previous)
    return OUTPUT


if __name__ == '__main__':
    print(build())
