"""Build the W14 dashboard from its locked Superstore extract and a blank workbook."""

import argparse
import hashlib
import json
from pathlib import Path

from cwtwb import TWBEditor
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
DASH = '2025_04_02_WW14_Profit_Ratio_Bubble_Chart'
TITLE = 'Which products have low profit ratio?'
RATIO = 'Profit Ratio'
PRODUCT = 'Product Name'
CATEGORY = 'Category Header'
SUBCATEGORY = 'Visible Subcategory'
REGION = 'Region * Sortkey'
DISPLAY = 'Product Name (Cat, SubCat)'
DEFAULT_PRODUCTS = [
    '3D Systems Cube Printer, 2nd Generation, Magenta',
    'Ativa V4110MDD Micro-Cut Shredder',
    'Cisco 8961 IP Phone Charcoal',
    'Cisco 9971 IP Video Phone Charcoal',
    'Cubify CubeX 3D Printer Double Head Print',
]


def selection_values(extract):
    """Compute each default East mark at the displayed product grain."""
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                      parameters={"log_config": ""}) as hp, Connection(hp.endpoint, extract) as conn:
        rows = conn.execute_list_query("""
            SELECT "Product Name", "Sub-Category", SUM("Sales"), SUM("Profit") / SUM("Sales")
            FROM "Extract"."Extract"
            WHERE "Region" = 'East' AND "Category" = 'Technology'
            GROUP BY "Product Name", "Sub-Category"
        """)
    values = {name: [sub, float(sales), float(ratio)] for name, sub, sales, ratio in rows
              if name in DEFAULT_PRODUCTS}
    assert set(values) == set(DEFAULT_PRODUCTS)
    return [
        ['Technology ▲', values[name][0], 'East*', 'All products', 'Technology', name, 'East',
         values[name][1], values[name][2]] for name in DEFAULT_PRODUCTS
    ]


def build(output=HERE / 'outputs/replicated-workbook.twbx'):
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    item, = lock['extracted_data']
    extract = HERE / item['file']
    if hashlib.sha256(extract.read_bytes()).hexdigest() != item['sha256']:
        raise ValueError('Superstore extract differs from its source lock')

    book = TWBEditor('')
    book.set_hyper_connection(str(extract))
    book.add_parameter('Expanded Category', datatype='string', default_value='Technology',
                       domain_type='any', internal_name='[Expanded Category]')
    book.add_parameter('Selected Region', datatype='string', default_value='East',
                       domain_type='any', internal_name='[Selected Region]')
    for field, formula in {
        CATEGORY: "[Category] + IIF([Category] = [Parameters].[Expanded Category], ' ▲', ' ▼')",
        SUBCATEGORY: "IIF([Category] = [Parameters].[Expanded Category], [Sub-Category], '')",
        REGION: "[Region] + IIF([Region] = [Parameters].[Selected Region], '*', '')",
        DISPLAY: "[Product Name] + ' (' + [Category] + ',' + [Sub-Category] + ')'",
        'Selection Group': "'All products'",
    }.items():
        book.add_calculated_field(field, formula, role='dimension', datatype='string',
                                  field_type='nominal', internal_name=f'[{field}]')
    for field, formula in {
        RATIO: 'SUM([Profit]) / SUM([Sales])',
        'Bubble Sort': '-[Profit Ratio]',
        'Regional Product Ratio': '{ FIXED [Product Name], [Region] : SUM([Profit]) / SUM([Sales]) }',
        'Selected Region Sort': '''{ FIXED [Product Name] :
            AVG(IF [Region] = [Parameters].[Selected Region] THEN -[Regional Product Ratio] END)
        }''',
    }.items():
        book.add_calculated_field(field, formula, datatype='real', internal_name=f'[{field}]')
    book.set_field_format(RATIO, '*0%;▲0%;0%')
    book.set_field_format('Sales', 'c"$"#,##0;("$"#,##0)')

    book.add_worksheet('Bubble')
    book.configure_layered_chart(
        'Bubble', columns=['Category', CATEGORY, SUBCATEGORY], rows=['Region', REGION],
        sort_mode='computed', sort_field=PRODUCT, sort_descending='AGG(Bubble Sort)',
        panes=[{'mark_type': 'Circle', 'color': 'AGG(Profit Ratio)', 'size': 'SUM(Sales)',
                'detail': PRODUCT, 'detail_extra': ['Selection Group']}],
    )
    book.configure_worksheet_style(
        'Bubble', hide_col_field_labels=True, hide_row_field_labels=True,
        header_formats=[{'field': CATEGORY, 'height': '41'}],
        label_formats=[{'field': 'Category', 'display': 'false'}, {'field': 'Region', 'display': 'false'}],
        table_dividers=[{'scope': 'rows', 'stroke-size': 1, 'line-visibility': 'on',
                         'line-pattern-only': 'solid', 'div-level': 0}],
    )
    book.set_worksheet_selection_relaxation('Bubble', enabled=False)

    book.add_worksheet('Table')
    book.configure_layered_chart(
        'Table', columns=['YEAR(Order Date)'], rows=[PRODUCT, DISPLAY, REGION],
        sort_mode='computed', sort_field=PRODUCT, sort_descending='AVG(Selected Region Sort)',
        panes=[{'mark_type': 'Circle', 'color': 'AGG(Profit Ratio)', 'size': 'SUM(Sales)',
                'label': 'AGG(Profit Ratio)', 'mark_sizing_off': True,
                'mark_style': {'size': '1.45', 'mark-labels-show': 'true'}}],
    )
    book.configure_worksheet_style(
        'Table', show_column_totals=True, hide_col_field_labels=True,
        pane_cell_style={'text-align': 'right'},
        table_formats=[{'attr': 'band-size', 'scope': 'rows', 'value': '1'}],
        color_style={'field': 'AGG(Profit Ratio)', 'palette': 'orange-blue-diverging', 'include_totals': True},
        header_formats=[{'field': DISPLAY, 'width': '512'}, {'field': REGION, 'width': '180'},
                        {'field': 'YEAR(Order Date)', 'total-label': 'Total', 'data-class': 'total'}],
        cell_formats=[{'field': REGION, 'height': '18'}],
        label_formats=[{'field': PRODUCT, 'display': 'false'},
                       {'field': DISPLAY, 'font-weight': 'bold', 'color': '#000000'}],
    )
    book.set_total_position('Table', columns='left')
    book.set_worksheet_selection_relaxation('Table', enabled=False)

    measures = [{'text': '\n'}, {'text': 'Sales:\t'}, {'field': 'SUM(Sales)', 'bold': True},
                {'text': '\n'}, {'text': 'Profit Ratio:\t'}, {'field': 'AGG(Profit Ratio)', 'bold': True}]
    book.configure_custom_tooltip('Bubble', [{'field': 'Category', 'bold': True}, {'text': '  '},
                                            {'field': SUBCATEGORY, 'bold': True}, {'text': '\n'},
                                            {'field': PRODUCT, 'bold': True, 'fontsize': 12}, *measures])
    book.configure_custom_tooltip('Table', [{'field': DISPLAY, 'bold': True, 'fontsize': 12}, *measures])

    book.set_worksheet_rich_title('Bubble', [
        {'text': '|| Overview ', 'fontsize': 16},
        {'text': 'Select a category to show its subcategories. Select circles to view product details.', 'fontsize': 10},
    ])
    book.set_worksheet_rich_title('Table', [
        {'text': '|| Detail ', 'fontsize': 16},
        {'text': 'Sorted by <[Parameters].[Selected Region]>* profit ratio', 'fontsize': 10},
    ])

    title = {'type': 'text', 'fixed_size': 790, 'style': {'margin': 4}, 'runs': [
        {'text': TITLE, 'bold': True, 'font_size': 16, 'font_color': '#000000', 'font_alignment': '0'},
    ]}
    legend = {'type': 'container', 'children': [
        {'type': 'container', 'direction': 'horizontal', 'children': [
            {'type': 'text', 'fixed_size': 140, 'runs': [
                {'text': 'Profit Ratio :', 'font_alignment': '0', 'font_color': '#000000'},
            ]},
            {'type': 'color', 'worksheet': 'Bubble', 'field': 'AGG(Profit Ratio)', 'pane_index': 1, 'show_title': False},
        ]},
        {'type': 'text', 'runs': [
            {'text': 'Sales :                    Size of Circle', 'font_alignment': '0', 'font_color': '#000000'},
        ]},
    ]}
    header = {'type': 'container', 'direction': 'horizontal', 'fixed_size': 64, 'children': [title, legend]}
    footer = {'type': 'container', 'direction': 'horizontal', 'fixed_size': 33, 'children': [
        {'type': 'text', 'text': 'CHALLENGE BY Yama G', 'font_size': 9},
        {'type': 'text', 'text': '#WOW2025  |  WEEK 14', 'font_size': 9},
    ]}
    challenge = 'https://www.workout-wednesday.com/2025%ef%bd%9714tab/'
    link = {'type': 'text', 'fixed_size': 31, 'runs': [
        {'text': challenge, 'hyperlink': f'tabdoc:load-url url=&quot;{challenge}&quot;',
         'font_alignment': '1', 'font_size': 10},
    ]}
    layout = {'type': 'container', 'children': [
        header,
        {'type': 'worksheet', 'name': 'Bubble', 'fit': 'entire', 'fixed_size': 318,
         'style': {'margin': 4, 'padding': 10}},
        {'type': 'worksheet', 'name': 'Table', 'fit': 'width', 'fixed_size': 354,
         'style': {'margin': 4, 'padding': 5}},
        footer, link,
    ]}
    book.add_dashboard(DASH, width=1400, height=800, layout=layout)
    book.add_dashboard_action(DASH, 'highlight', source_sheet='Bubble', target_sheet='Bubble',
                              fields=['Selection Group'], caption='Keep all bubbles visible')
    book.add_dashboard_action(DASH, 'filter', source_sheet='Bubble', target_sheet='Table',
                              fields=[PRODUCT], caption='Filter Products')
    book.initialize_dashboard_filter_action(DASH, 'Filter Products', {PRODUCT: DEFAULT_PRODUCTS})
    book.add_dashboard_action(DASH, 'parameter', source_sheet='Bubble', source_field='Category',
                              target_parameter='Expanded Category', clear_behavior='set-value',
                              clear_value='s:LROOT:', caption='Expand Category')
    book.add_dashboard_action(DASH, 'parameter', source_sheet='Bubble', source_field='Region',
                              target_parameter='Selected Region', caption='Select Region')
    book.set_worksheet_hidden('Bubble', True)
    book.set_worksheet_hidden('Table', True)
    book.set_dashboard_mark_selection(
        DASH, 'Bubble', x_fields=['Category', CATEGORY, SUBCATEGORY], y_fields=['Region', REGION],
        columns=[CATEGORY, SUBCATEGORY, REGION, 'Selection Group', 'Category', PRODUCT, 'Region',
                 'SUM(Sales)', 'AGG(Profit Ratio)'],
        values=selection_values(extract),
    )
    book.set_active_dashboard(DASH)
    print(book.save(output, validate=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'outputs/replicated-workbook.twbx')
    build(parser.parse_args().output)
