"""Build the blind wine tasting workbook from its locked Hyper extract."""

import hashlib
import json
from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASHBOARD = '20230719_WW29_Blind_Wine_Tasting'
BACKGROUND = '#f6f6f4'
SCORE_FORMAT = 'n0.#'
PALETTE = {'Red': '#e15759', 'White': '#8fb202', 'Partially Correct': '#f7d4b1',
           'Incorrect': '#d5d5d5', 'Total': '#ffffff'}
ROW = 'Display Taster'
SORT = 'Sort by...'
COLUMNS = ['Wine Type', 'Wine', 'Score Type']


def define_fields(editor):
    aliases = {kind: f'{kind} Score' for kind in ('Overall', 'Red', 'White')}
    editor.add_parameter(SORT, datatype='string', domain_type='list', internal_name='[Parameter 1]',
                         default_value='Overall', alias=aliases['Overall'],
                         allowed_values=list(aliases), allowed_aliases=aliases)

    def dimension(name, formula):
        editor.add_calculated_field(name, formula, internal_name=f'[{name}]', datatype='string',
                                    role='dimension', field_type='nominal')

    def measure(name, formula):
        editor.add_calculated_field(name, formula, internal_name=f'[{name}]', datatype='real',
                                    role='measure', field_type='quantitative', default_format=SCORE_FORMAT)

    # The author's two URLs sort in the same order as Country and Grape.
    dimension('Icon', 'IF [Score Type] = "Grape" THEN '
                      '"https://workout-wednesday.com/wp-content/uploads/2023/07/Grapes.png" '
                      'ELSE "https://workout-wednesday.com/wp-content/uploads/2023/07/Globe.png" END')
    editor.set_field_image_role('Icon', 'url')
    dimension(ROW, '"Taster " + STR([Taster])')
    for wine_type in ('Red', 'White'):
        measure(f'{wine_type} Score', f'{{ FIXED [Taster] : SUM(IF [Wine Type] = "{wine_type}" THEN [Score] ELSE 0 END) }}')
    measure('Overall Score', '[Red Score] + [White Score]')
    measure('Sort Score', 'CASE [Parameters].[Parameter 1] WHEN "Red" THEN [Red Score] '
                          'WHEN "White" THEN [White Score] ELSE [Overall Score] END')
    measure('Score on Total', 'IF COUNT([Score]) > 1 THEN SUM([Score]) END')
    dimension('Result', 'IF [Score] = 1 THEN "Correct" ELSEIF [Score] = 0.5 THEN "Partially Correct" '
                        'ELSE "Incorrect" END')
    dimension('Legend Color', 'IF [Score] = 1 THEN [Wine Type] ELSE [Result] END')
    dimension('Cell Color', 'IF COUNT([Score]) > 1 THEN "Total" ELSE ATTR([Legend Color]) END')
    dimension('Hover Heading', 'IF COUNT([Score]) = 1 THEN ATTR([Wine Type]) + ": " + ATTR([Wine]) '
                               'ELSE "Score" END')
    dimension('Hover Details', 'IF COUNT([Score]) = 1 THEN '
              'IF MIN([Score]) = 1 THEN "correctly identified" '
              'ELSEIF MIN([Score]) = 0.5 THEN "partially identified" '
              'ELSE "was unable to identify" END + " the " + ATTR([Score Type]) + " of the wine" '
              'ELSE "earned " + STR(SUM([Score])) END')
    editor.set_field_format('Score', SCORE_FORMAT)


def add_matrix(editor):
    editor.add_worksheet('Viz')
    editor.configure_chart('Viz', mark_type='Square', rows=[ROW], columns=[*COLUMNS[:2], 'Icon'],
                           color='AGG(Cell Color)', color_map=PALETTE, label='AGG(Score on Total)',
                           sort_field=ROW, sort_descending='MIN(Sort Score)',
                           tooltip=['AGG(Hover Heading)', 'AGG(Hover Details)', 'MIN(Score)'])
    editor.configure_subtotals('Viz', measure_fields=['Score on Total'], aggregation='Automatic',
                               subtotal_fields=['Wine Type'], label='Score')
    editor.configure_worksheet_style(
        'Viz', background_color=BACKGROUND, hide_row_field_labels=True, hide_col_field_labels=True,
        hide_borders=True, hide_table_dividers=True, show_column_totals=True, hide_sort_controls=True,
        pane_mark_style={'size': '1.4', 'mark-labels-show': 'true', 'mark-labels-cull': 'false'},
        pane_cell_style={'text-align': 'center', 'vertical-align': 'center'},
        label_formats=[{'field': 'Wine', 'attr': 'vertical-align', 'value': 'top'},
                       {'field': 'Wine Type', 'attr': 'font-size', 'value': '11'}],
        header_formats=[{'field': 'Wine Type', 'attr': 'total-label', 'data-class': 'total',
                         'value': 'Overall Score'},
                        {'field': 'Wine', 'attr': 'total-label', 'data-class': 'subtotal', 'value': 'Score'},
                        {'attr': 'border-style', 'data-class': 'total', 'value': 'solid'},
                        {'attr': 'border-color', 'data-class': 'total', 'value': '#ffffff'},
                        {'attr': 'border-width', 'data-class': 'total', 'value': '2'}],
    )
    editor.configure_custom_tooltip('Viz', [
        {'field': 'AGG(Hover Heading)', 'bold': True, 'fontsize': '12'}, {'text': '\n'},
        {'field': ROW, 'bold': True}, {'text': ' '}, {'field': 'AGG(Hover Details)'},
    ])


def add_legend(editor):
    for name, values, columns in [('Legend - Correct', ['Correct'], ['Result', 'Wine Type']),
                                  ('Legend - Not Correct', ['Partially Correct', 'Incorrect'], ['Result'])]:
        editor.add_worksheet(name)
        editor.configure_chart(name, mark_type='Square', columns=columns, color='Legend Color',
                               color_map=PALETTE, label='AVG(Score)',
                               filters=[{'column': 'Result', 'values': values}])
        editor.configure_worksheet_style(name, background_color=BACKGROUND, hide_col_field_labels=True,
                                         hide_borders=True, hide_table_dividers=True, disable_tooltip=True,
                                         pane_mark_style={'size': '1.9', 'mark-labels-show': 'true'},
                                         header_formats=[{'field': 'Wine Type', 'attr': 'display', 'value': 'false'}]
                                         if name == 'Legend - Correct' else None)


def add_exports(editor):
    editor.add_worksheet('Tasting Details')
    editor.configure_chart('Tasting Details', mark_type='Text', rows=[ROW, *COLUMNS, 'Result'],
                           label='MIN(Score)', sort_field=ROW, sort_descending='MIN(Sort Score)')
    editor.add_worksheet('Taster Scores')
    editor.configure_chart('Taster Scores', mark_type='Text', rows=[ROW], columns=['Measure Names'],
                           label='Multiple Values', measure_values=['MIN(Red Score)', 'MIN(White Score)',
                                                                   'MIN(Overall Score)'],
                           sort_field=ROW, sort_descending='MIN(Sort Score)')


def add_dashboard(editor):
    def group(direction, children, **options):
        return {'type': 'container', 'direction': direction, 'children': children,
                'style': {'background-color': BACKGROUND}, **options}

    def text(content, size, align='0', **options):
        return {'type': 'text', 'runs': [{'text': content, 'font_size': str(size),
                'font_alignment': align, 'font_color': '#222222'}], **options}

    def sheet(name, **options):
        return {'type': 'worksheet', 'name': name, 'show_title': False, 'fit': 'entire', **options}

    title = {'type': 'text', 'runs': [
        {'text': 'Blind leading the blind\n', 'font_size': '19', 'font_color': '#222222'},
        {'text': 'Results of the Oxford-Cambridge Varsity blind wine tasting match, February 2017',
         'font_size': '10', 'font_color': '#222222'},
    ]}
    header = group('horizontal', [title, sheet('Legend - Correct', fixed_size=205),
                   sheet('Legend - Not Correct', fixed_size=205),
                   {'type': 'paramctrl', 'parameter': SORT, 'mode': 'compact', 'fixed_size': 135,
                    'style': {'background-color': BACKGROUND}}], fixed_size=72)
    credits = group('horizontal', [text('CHALLENGE BY : DONNA COLES', 9),
                    text('#WOW2023  |  WEEK 29', 9, '1'), text('INSPIRED BY: EMMA WHYTE', 9, '2')], fixed_size=36)
    url = 'https://workout-wednesday.com/2023w29tab/'
    link = {'type': 'text', 'fixed_size': 34, 'runs': [
        {'text': url, 'font_size': '9', 'font_alignment': '1',
         'hyperlink': f'tabdoc:load-url url="{url}"', 'font_color': '#237ca3'}]}
    editor.add_dashboard(DASHBOARD, width=1600, height=800,
                         worksheet_names=['Viz', 'Legend - Correct', 'Legend - Not Correct'],
                         layout=group('vertical', [header, sheet('Viz'), credits, link]))
    for name in ['Viz', 'Legend - Correct', 'Legend - Not Correct']:
        editor.set_worksheet_hidden(name)
    editor.set_active_dashboard(DASHBOARD)


def build():
    if (HERE / 'evidence/batch-ready.json').exists() and OUTPUT.exists():
        raise FileExistsError(f'Frozen workbook: {OUTPUT}')
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    record, = lock['extracted_data']
    source = HERE / record['file']
    assert source.stat().st_size == record['bytes']
    assert hashlib.sha256(source.read_bytes()).hexdigest() == record['sha256']
    editor = TWBEditor('')
    editor.set_hyper_connection(str(source))
    define_fields(editor)
    add_matrix(editor)
    add_legend(editor)
    add_exports(editor)
    add_dashboard(editor)
    OUTPUT.parent.mkdir(exist_ok=True)
    editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == '__main__':
    print(build())
