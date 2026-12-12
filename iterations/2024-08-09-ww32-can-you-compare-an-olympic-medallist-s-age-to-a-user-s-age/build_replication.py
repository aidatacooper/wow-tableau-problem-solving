"""Build the Olympic age trellis from the locked medal records and an empty TWB."""
import hashlib
import json
from pathlib import Path

from cwtwb import TWBEditor
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASHBOARD = 'Olympic Medallist Ages'
PARAMETER = '[Parameters].[Parameter 1]'
AGE = 'Plot Age'
COUNT = 'COUNT(Medal)'
ATHLETES = 'MIN(Athletes at Age or Later)'
COLORS = {'Bronze': '#ba7e45', 'Silver': '#d3d3d3', 'Gold': '#f5c75f'}
MEDALS = ('Gold', 'Silver', 'Bronze')
MEASURES = ('Avg Age Per Sport', *(f'Avg Age Per Sport - {medal}' for medal in MEDALS),
            'Youngest Age Per Sport', 'Oldest Age Per Sport')
HEADERS = ('Sport', 'Average Heading', 'Medal Heading', 'Age Range Heading')


def locked_sports():
    entry, = json.loads((HERE / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = HERE / entry['file']
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
        raise ValueError('Locked medal extract hash mismatch')
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, path) as connection:
            sport_rows = connection.execute_list_query('SELECT DISTINCT "Sport" FROM "Extract"."Extract"')
    return path, sorted(sport for sport, in sport_rows)


def configure_fields(editor, sports):
    editor.add_parameter('pAge', 'integer', '42', domain_type='any', internal_name='[Parameter 1]')

    def calc(name, formula, datatype='integer', role='measure', kind='quantitative'):
        editor.add_calculated_field(name, formula, datatype=datatype, role=role, field_type=kind)

    calc(AGE, '[Age]', role='dimension')
    calc('Olympic Year', 'STR([Year])', 'string', 'dimension', 'nominal')
    grouping = ' '.join(f'WHEN "{sport}" THEN "{i // 5}"' for i, sport in enumerate(sports))
    calc('Row', f'CASE [Sport] {grouping} END', 'string', 'dimension', 'nominal')
    values = ('AVG([Age])', *(f'AVG(IF [Medal] = "{medal}" THEN [Age] END)' for medal in MEDALS),
              'MIN([Age])', 'MAX([Age])')
    for name, value in zip(MEASURES, values, strict=True):
        calc(name, f'INT({{ FIXED [Sport] : {value} }})')
    calc('Average Heading', '"Avg Medalling Age: " + STR([Avg Age Per Sport])', 'string', 'dimension', 'nominal')
    medals_heading = ' + "  " + '.join(f'"{m}: " + STR(IFNULL([Avg Age Per Sport - {m}], 0))' for m in MEDALS)
    calc('Medal Heading', medals_heading, 'string', 'dimension', 'nominal')
    calc('Age Range Heading', '"Youngest: " + STR([Youngest Age Per Sport]) + "  Oldest: " + '
         'STR([Oldest Age Per Sport])', 'string', 'dimension', 'nominal')
    calc('Athletes at Age or Later', f'{{ FIXED : COUNTD(IF [Age] >= {PARAMETER} THEN [Name] END) }}')
    calc('Age Threshold', f'IF {PARAMETER} <= {{ FIXED : MAX([Age]) }} THEN '
         f'MAX({PARAMETER}, {{ FIXED : MIN([Age]) }}) END')
    calc('Oldest Medallist', '{ FIXED : MAX([Age]) }')
    calc('Medal Stack', 'CASE [Medal] WHEN "Bronze" THEN 3 WHEN "Silver" THEN 2 WHEN "Gold" THEN 1 END')
    for medal in MEDALS:
        calc(f'Tooltip {medal}', f'IF [Medal] = "{medal}" THEN UPPER([Medal]) ELSE "" END',
             'string', 'dimension', 'nominal')
    editor.set_datasource_color_palette('Medal', COLORS)


def configure_row(editor, sheet, row):
    editor.add_worksheet(sheet)
    editor.configure_layered_chart(
        sheet, columns=[*HEADERS, AGE], rows=[COUNT], fold_axes=False,
        filters=[{'column': 'Row', 'values': [str(row)]}],
        sort_field='Medal', sort_descending='MAX(Medal Stack)', sort_mode='computed',
        panes=[{'axis': COUNT, 'mark_type': 'Bar', 'color': 'Medal', 'detail': 'Name',
                'detail_extra': ['Event', 'Olympic Year', ATHLETES], 'mark_style': {'size': '0.63'}}],
    )
    editor.configure_worksheet_style(
        sheet, hide_gridlines=True, hide_zeroline=True, hide_table_dividers=True,
        hide_col_field_labels=True, hide_row_field_labels=True,
        table_formats=[{'attr': 'show-null-value-warning', 'value': 'false'}],
        axis_style={'per_field': [
            {'field': COUNT, 'scope': 'rows', 'class': '0', 'attr': 'display', 'value': 'false'},
            {'field': AGE, 'scope': 'cols', 'class': '0', 'attr': 'title', 'value': ''},
        ]},
        label_formats=[{'field': field, 'font-size': size, 'font-weight': weight, 'color': color}
                       for field, size, weight, color in zip(HEADERS, (14, 12, 10, 9),
                               ('bold', 'bold', 'bold', 'normal'), ('#000000', '#000000', '#000000', '#555555'), strict=True)],
        header_formats=[{'field': 'Average Heading', 'height': 32}, {'field': 'Medal Heading', 'height': 22}],
    )
    for field, fill in (('MIN(Age Threshold)', '#f5f5f5'), ('MAX(Oldest Medallist)', '#00000000')):
        message = editor.add_reference_line(sheet, axis_field=AGE, value_field=field, formula='min',
                                            scope='per-cell', label_type='none', probability=None, tooltip='')
        editor.configure_reference_line_style(sheet, message.split("'")[1], {
            'fill-above': fill, 'fill-below': '#00000000', 'stroke-size': 0, 'line-visibility': 'off',
        })
    editor.configure_custom_tooltip(sheet, [
        {'field': 'Name', 'bold': True, 'fontsize': 15}, {'text': ' ('}, {'field': AGE},
        {'text': ')\nearned a '},
        *({'field': f'ATTR(Tooltip {medal})', 'fontcolor': color, 'bold': True, 'fontsize': 15}
          for medal, color in zip(MEDALS, ('#b97900', '#777777', '#9d5c30'), strict=True)),
        {'text': ' medal in '}, {'field': 'Olympic Year', 'bold': True}, {'text': '\nin '},
        {'field': 'Sport', 'bold': True}, {'text': ' - '}, {'field': 'Event', 'bold': True},
    ])


def add_audit(editor):
    editor.add_worksheet('Data')
    measures = [f'MIN({m})' for m in MEASURES]
    editor.configure_chart('Data', mark_type='Text', rows=['Sport', 'Row'], columns=['Measure Names'],
                           label='Measure Values', measure_values=measures)
    editor.set_measure_name_aliases('Data', dict(zip(measures, MEASURES, strict=True)))
    editor.add_worksheet('Threshold Audit')
    editor.configure_chart('Threshold Audit', mark_type='Text', columns=['Measure Names'],
                           label='Measure Values', measure_values=[ATHLETES])
    editor.set_measure_name_aliases('Threshold Audit', {ATHLETES: 'Athletes at Age or Later'})


def add_dashboard(editor, sheets):
    def zone(kind, x, y, width, height, **options):
        return {'type': kind, 'absolute': {'x': x, 'y': y, 'w': width, 'h': height}, **options}

    def text(content, x, y, width, height, size, align='center'):
        return zone('text', x, y, width, height,
                    runs=[{'text': content, 'font_size': size, 'font_color': '#222222', 'align': align}])

    editor.set_worksheet_rich_title(sheets[0], [
        {'text': f'<{ATHLETES}> athletes have medalled at age         or later in the Summer Olympics',
         'fontsize': 16, 'fontalignment': 1, 'fontcolor': '#000000'},
    ])
    zones = [text('Can you compare an Olympic medallist’s age to a user’s age?', 0, 0, 100000, 2100, 18)]
    for i, (sheet, y) in enumerate(zip(sheets, (2100, 18400, 31350, 44300, 57250, 70200, 83150), strict=True)):
        zones.append(zone('worksheet', 0, y, 100000, 16300 if i == 0 else 12950,
                          name=sheet, show_title=i == 0, fit='entire'))
    zones.extend([
        zone('paramctrl', 49500, 2700, 2667, 1800, parameter='pAge', mode='type_in', show_title=False),
        text('CHALLENGE BY Kyle Yetter', 500, 96150, 30000, 1050, 8, 'left'),
        text('#WOW2024  |  WEEK 32', 34000, 96150, 32000, 1050, 8),
        text('DATA  |  120 Years of Olympic History via Sports Reference', 0, 97450, 100000, 1050, 8),
        text('workout-wednesday.com/2024w32tab/', 0, 98800, 100000, 1100, 8),
    ])
    editor.add_dashboard(DASHBOARD, width=1200, height=2000, worksheet_names=sheets,
                         layout={'type': 'container', 'direction': 'floating', 'children': zones})
    for sheet in sheets:
        editor.set_worksheet_hidden(sheet)
    editor.set_active_dashboard(DASHBOARD)


def build():
    source, sports = locked_sports()
    editor = TWBEditor('')
    editor.set_hyper_connection(str(source))
    configure_fields(editor, sports)
    sheets = [f'Row{i}' for i in range(1, 8)]
    for i, sheet in enumerate(sheets):
        configure_row(editor, sheet, i)
    add_audit(editor)
    add_dashboard(editor, sheets)
    editor.save(OUTPUT)
    return OUTPUT


if __name__ == '__main__':
    print(build())
