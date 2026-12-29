"""Author three native views from the locked Campaign, Experiments and CRM extracts."""

import hashlib
import json
from pathlib import Path

import cwtwb
from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASH = '2024_01_10_WW02_Time_Focused_Gantt'
URL = 'https://workout-wednesday.com/2024w02tab/'
HIGHLIGHT = '[Parameters].[Highlight Date]'
DAYS = '[Parameters].[Days]'
DATE_FORMAT = '*dd mmm yy'
CAMPAIGN = dict(zip('ABCDEFG', ('#9ebe2f', '#1d5c7e', '#51534a', '#ef8d00', '#e15759', '#559b9c', '#645587')))
STATUS = {'Active': '#9ebe2f', 'Decision Made': '#76b7b2', 'Abandoned': '#ef8d00', 'Archived': '#e15759'}
EMAIL = {'Campaign': '#559b9c', 'Product': '#9ebe2f', 'Promotional': '#1d5c7e'}
SOURCES = {'Campaigns': 'inputs/federated_0m4xlot0c78o8213767xa1.hyper',
           'Experiments': 'inputs/federated_1dkuwn31de75l512ybmcm1.hyper',
           'Emails': 'inputs/federated_0bryg931f54wea13ryazw0.hyper'}


def dimension(editor, name, formula, datatype='string', field_type='nominal', fmt=''):
    editor.add_calculated_field(name, formula, datatype=datatype, role='dimension',
                                field_type=field_type, internal_name=f'[{name}]', default_format=fmt)


def window(editor):
    for endpoint, direction in [('Window Start', '-'), ('Window End', '')]:
        dimension(editor, endpoint, f"DATE(DATEADD('day', {direction}{DAYS}, {HIGHLIGHT}))", 'date', 'ordinal')
    dimension(editor, 'Focus Date', f'DATE({HIGHLIGHT})', 'date', 'ordinal', DATE_FORMAT)


def reference(editor, sheet, axis):
    editor.add_reference_line(sheet, axis_field=axis, value_field='Focus Date', scope='per-table',
                              formula='min', label_type='none', probability=None)
    editor.configure_reference_line_style(sheet, 'refline0', {
        'line-visibility': 'on', 'line-pattern-only': 'dotted', 'stroke-color': '#000000',
        'stroke-size': '2', 'fill-above': '#00000000', 'fill-below': '#00000000',
    })


def title(editor, sheet, heading, colors):
    # Cloud trims a rich-text run made up only of ordinary spaces.
    runs = [{'text': heading + '\N{NO-BREAK SPACE}' * 5, 'fontsize': 15}]
    for i, (name, color) in enumerate(colors.items()):
        if i:
            runs.append({'text': '  |  ', 'fontsize': 15})
        runs.append({'text': name, 'fontsize': 15, 'bold': True, 'fontcolor': color})
    editor.set_worksheet_rich_title(sheet, runs)


def chart_style(editor, sheet, axis, *, identifier=None, field_width=36, height=None):
    date_axis = f'EXACTDATE({axis})'
    labels = [{'field': date_axis, 'text-format': DATE_FORMAT}]
    axes = [{'field': date_axis, 'scope': 'cols', 'class': '0', 'attr': 'title', 'value': ''}]
    headers, cells = [], []
    if identifier:
        labels.extend([{'field': 'Chronological Order', 'display': 'false'},
                       {'field': identifier, 'text-align': 'right' if sheet == 'Campaigns' else 'left'}])
        headers.append({'field': identifier, 'width': str(field_width)})
        if height:
            cells.append({'field': identifier, 'height': str(height)})
    else:
        axes.append({'field': 'SUM(Sent)', 'scope': 'rows', 'class': '0', 'attr': 'title', 'value': ''})
        labels.append({'field': 'SUM(Sent)', 'text-format': 'n#,##0,K;-#,##0,K;0K'})
        cells.append({'field': 'SUM(Sent)', 'text-format': 'n#,##0;-#,##0'})
        for scope in ('cols', 'rows'):
            axes.extend({'scope': scope, 'attr': attr, 'value': value} for attr, value in (
                ('tick-color', '#00000000'), ('stroke-size', '0'), ('line-visibility', 'off'),
            ))
    editor.configure_worksheet_style(sheet, hide_gridlines=True, hide_zeroline=True,
                                     hide_table_dividers=True, hide_row_field_labels=True,
                                     label_formats=labels, header_formats=headers, cell_formats=cells,
                                     axis_style={'per_field': axes},
                                     table_formats=[{'attr': 'show-null-value-warning', 'value': 'false'}])


def gantt(editor, sheet, *, start, end, raw_id, identifier, category, palette, heading):
    experiment = sheet == 'Experiments'
    window(editor)
    dimension(editor, 'Chronological Order', f'[{start}]', 'date', 'ordinal')
    dimension(editor, identifier, f'[{raw_id}]', 'integer', 'ordinal')
    if experiment:
        dimension(editor, 'Experiment Status', 'CASE [status]\n' + '\n'.join(
            f'WHEN "{label.lower().replace(" ", "_")}" THEN "{label}"' for label in STATUS
        ) + '\nELSE [status] END')
    effective = f'IFNULL([{end}], TODAY())' if experiment else f'[{end}]'
    dimension(editor, 'Effective End', effective, 'date', 'ordinal', DATE_FORMAT)
    dimension(editor, 'In Window', f'NOT ISNULL([{start}]) AND [Effective End] > [Window Start] AND [{start}] < [Window End]', 'boolean')
    editor.add_calculated_field('Duration', f"DATEDIFF('day', [{start}], [Effective End])",
                                datatype='integer', internal_name='[Duration]')
    editor.set_field_format(start, DATE_FORMAT)
    editor.set_field_format(end, DATE_FORMAT)
    editor.add_worksheet(sheet)
    tooltip_fields = [f'ATTR({end})']
    if experiment:
        tooltip_fields.append('ATTR(Effective End)')
    editor.configure_chart(sheet, mark_type='GanttBar', columns=[f'EXACTDATE({start})'],
                           rows=['Chronological Order', identifier], color=category, color_map=palette,
                           size='SUM(Duration)', tooltip=tooltip_fields,
                           filters=[{'column': 'In Window', 'values': [True]}])
    chart_style(editor, sheet, start, identifier=identifier, field_width=92 if experiment else 36,
                height=20 if experiment else 22)
    reference(editor, sheet, start)
    runs = [dict(text='Experiment ' if experiment else 'Campaign ', bold=True), {'field': identifier, 'bold': True},
            {'text': '  |  '}, {'field': category, 'bold': True}, {'text': '\n'},
            {'field': 'Chronological Order'}, {'text': ' – '}, {'field': f'ATTR({end})'}]
    if experiment:
        runs.extend([{'text': '\nEffective end  '}, {'field': 'ATTR(Effective End)'}])
    editor.configure_custom_tooltip(sheet, runs)
    title(editor, sheet, heading, palette)


def emails(editor):
    sheet = 'Emails'
    window(editor)
    dimension(editor, 'In Window', '[Date] > [Window Start] AND [Date] < [Window End]', 'boolean')
    editor.set_field_format('Date', DATE_FORMAT)
    editor.add_worksheet(sheet)
    editor.configure_layered_chart(sheet, columns=['EXACTDATE(Date)'], rows=['SUM(Sent)'],
                                   synchronized=False, fold_axes=False,
                                   panes=[{'mark_type': 'Bar', 'color': 'Email Type', 'color_map': EMAIL,
                                           'tooltip': ['MIN(Date)'],
                                           'mark_style': {'size': '1'}, 'mark_sizing': {
                                               'mark-sizing-setting': 'marks-scaling-on',
                                               'mark-alignment': 'mark-alignment-left',
                                               'use-custom-mark-size': False,
                                               'custom-mark-size-in-axis-units': 1.0}}],
                                   filters=[{'column': 'In Window', 'values': [True]}])
    chart_style(editor, sheet, 'Date')
    reference(editor, sheet, 'Date')
    editor.configure_custom_tooltip(sheet, [{'field': 'Email Type', 'bold': True}, {'text': '  |  '},
                                          {'field': 'MIN(Date)'}, {'text': '\nSent  '},
                                          {'field': 'SUM(Sent)', 'bold': True}])
    title(editor, sheet, 'CRM Emails Sent', EMAIL)


def dashboard(editor):
    def group(direction, children, size=None):
        return {'type': 'container', 'direction': direction, 'children': children,
                **({'fixed_size': size} if size is not None else {})}

    def text(value, size, align=0, **options):
        return {'type': 'text', 'runs': [{'text': value, 'font_size': size, 'font_alignment': align, **options}]}

    header = group('horizontal', [
        text('Can you create a time-focused Gantt Chart?', 18, bold=True, font_color='#000000'),
        {'type': 'paramctrl', 'parameter': 'Highlight Date', 'mode': 'datetime', 'fixed_size': 156},
        {'type': 'paramctrl', 'parameter': 'Days', 'mode': 'type_in', 'fixed_size': 98},
    ], 56)
    plots = [{'type': 'worksheet', 'name': name, 'show_title': True, 'fixed_size': 344,
              'fit': 'entire' if name == 'Emails' else 'width'} for name in SOURCES]
    credits = group('horizontal', [text('CHALLENGE BY : Kyle Yetter', 8), text('#WOW2024  |  WEEK 2', 8, 1),
                                   text('AUTHOR REFERENCE : Donna Coles', 8, 2)], 31)
    link = text(URL, 10, 1, font_color='#007c9e', hyperlink=f'tabdoc:load-url url="{URL}"')
    editor.add_dashboard(DASH, width=1200, height=1170, worksheet_names=list(SOURCES),
                         layout={**group('vertical', [header, *plots, credits, link]), 'style': {'padding': 8}})
    editor.set_worksheet_hidden('Campaigns')
    editor.set_active_dashboard(DASH)


def build():
    if cwtwb.__version__ != '0.29.0a4':
        raise RuntimeError(f'Expected cwtwb 0.29.0a4, got {cwtwb.__version__}')
    if (HERE / 'evidence/batch-ready.json').exists():
        raise FileExistsError('Rebuild in an isolated copy without the frozen receipt.')
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))
    expected = {record['file']: record for record in lock['extracted_data']}
    editor = TWBEditor('')
    editor.add_parameter('Highlight Date', 'date', '#2023-12-01#', 'any', internal_name='[Highlight Date]')
    editor.add_parameter('Days', 'integer', '120', 'any', internal_name='[Days]')
    for name, file in SOURCES.items():
        src = HERE / file
        if hashlib.sha256(src.read_bytes()).hexdigest() != expected[file]['sha256']:
            raise ValueError(f'Locked input hash mismatch: {file}')
        if name == 'Campaigns':
            editor.set_hyper_connection(str(src))
            gantt(editor, name, start='Start Date', end='End Date', raw_id='Campaign', identifier='Campaign ID',
                  category='Category', palette=CAMPAIGN, heading='Marketing Campaigns')
        elif name == 'Experiments':
            editor.add_hyper_datasource(name, str(src))
            gantt(editor, name, start='start_time', end='end_time', raw_id='experiment_id', identifier='Experiment ID',
                  category='Experiment Status', palette=STATUS, heading='Experiments')
        else:
            editor.add_hyper_datasource(name, str(src))
            emails(editor)
    dashboard(editor)
    OUTPUT.parent.mkdir(exist_ok=True)
    editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == '__main__':
    print(build())
