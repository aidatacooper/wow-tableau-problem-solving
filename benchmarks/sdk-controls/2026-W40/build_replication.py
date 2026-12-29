from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'

from collections import defaultdict
from datetime import date, timedelta
from statistics import mean, stdev

DASH = 'Weekly check-in'
WEEKS = [date(2026, 6, 21) + timedelta(weeks=index) for index in range(8)]


def derive(source):
    weeks = defaultdict(float)
    for day, metric, value in source.execute_list_query('SELECT * FROM "Extract"."Extract"'):
        day = date(day.year, day.month, day.day)
        weeks[metric, day - timedelta(days=(day.weekday() + 1) % 7)] += value
    rows = []
    for week in WEEKS:
        for metric in ('Profit', 'Sales'):
            current = weeks[metric, week]
            for comparison, offsets in [('Usual', range(-13, 0)), ('Last year', range(-64, -51))]:
                history = [weeks[metric, week + timedelta(weeks=offset)] for offset in offsets]
                average, deviation = mean(history), stdev(history)
                if current > average + deviation:
                    state, answer, outside = 'Above range', 'Yes ▲', current - average - deviation
                elif current < average - deviation:
                    state, answer, outside = 'Below range', 'No ▼', current - average + deviation
                elif current >= average:
                    state, answer, outside = 'At or above average', 'Yes', 0
                else:
                    state, answer, outside = 'Below average', 'No', 0
                for slot in range(14):
                    shown = weeks[metric, week + timedelta(weeks=slot-13)]
                    previous = weeks[metric, week + timedelta(weeks=slot-65)]
                    chart_week = (week + timedelta(weeks=slot-13)).isoformat()
                    rows.append((week.isoformat(), metric, comparison, slot, current, average, deviation, current-average,
                                 outside, state, answer, shown, previous, chart_week))
    return [('Week start','text'), ('Metric','text'), ('Comparison','text'), ('Slot','int'), ('This week','float'),
            ('Average','float'), ('Sample SD','float'), ('Gap','float'), ('Beyond range','float'), ('State','text'),
            ('Answer','text'), ('This year','float'), ('Last year','float'), ('Chart week','text')], rows


def views(editor):
    editor.add_parameter('Selected week', datatype='string', domain_type='list', default_value=WEEKS[-1].isoformat(),
                         allowed_values=[week.isoformat() for week in WEEKS])
    editor.add_calculated_field('Show chosen week', '[Week start] = [Selected week]', datatype='boolean', role='dimension')
    editor.add_calculated_field('In line window', '[Slot] >= 1', datatype='boolean', role='dimension')
    editor.add_calculated_field('Tile', '[Slot]=13', datatype='boolean', role='dimension')
    editor.add_calculated_field('Range upper', '[Average] + [Sample SD]', datatype='real')
    editor.add_calculated_field('Range lower', '[Average] - [Sample SD]', datatype='real')
    editor.add_calculated_field('Usual average', 'IF [Slot]<13 THEN [Average] END', datatype='real')
    editor.add_calculated_field('Usual upper', 'IF [Slot]<13 THEN [Range upper] END', datatype='real')
    editor.add_calculated_field('Usual lower', 'IF [Slot]<13 THEN [Range lower] END', datatype='real')
    editor.add_calculated_field('Bar reference', 'IF [Slot] < 13 THEN [This year] END', datatype='real')
    editor.add_calculated_field('Current bar', 'IF [Slot]=13 THEN [State] ELSE "History" END', datatype='string', role='dimension')
    editor.add_calculated_field('Metric order', 'IF [Metric] = "Sales" THEN 1 ELSE 0 END', datatype='integer', role='measure')
    editor.add_calculated_field('Average amount', '[Average]', datatype='real')
    editor.add_calculated_field('Change amount', '[Gap]', datatype='real')
    editor.add_calculated_field('Week amount', '[This week]', datatype='real')
    editor.add_calculated_field('Range note', 'IF [Beyond range] > 0 THEN "▲ Above range by $" + STR(INT(ROUND([Beyond range],0))) ELSEIF [Beyond range] < 0 THEN "▼ Below range by $" + STR(INT(ROUND(ABS([Beyond range]),0))) ELSE "" END', datatype='string', role='dimension')
    editor.set_field_format('Average amount', 'n"$"#,##0;-"$"#,##0')
    editor.set_field_format('Week amount', 'n"$"#,##0;-"$"#,##0')
    editor.set_field_format('Change amount', '*+"$"#,##0;-"$"#,##0;"$"0')
    editor.add_calculated_field('Current series', '"This year"', datatype='string', role='dimension')
    editor.add_calculated_field('Prior series', '"Last year"', datatype='string', role='dimension')
    for field in ('This week', 'Average', 'Gap', 'Beyond range', 'This year', 'Last year'):
        editor.set_field_format(field, '$#,##0;($#,##0)')
    paint = {'Above range':'#2063b0','At or above average':'#a6c0e1','Below average':'#e4a59f','Below range':'#a83634','History':'#bcc8d6'}
    chosen = [{'column':'Show chosen week', 'values':[True]}]
    sort_metrics = dict(sort_field='Metric', sort_descending='MAX(Metric order)', sort_mode='computed')
    tiles = chosen + [{'column': 'Tile', 'values': [True]}]
    editor.add_worksheet('Weekly answers')
    editor.configure_layered_chart('Weekly answers', columns=['Metric'], rows=['Comparison'], filters=tiles, **sort_metrics,
        panes=[{'mark_type': 'Square', 'color': 'State', 'color_map': paint, 'label': 'Answer', 'label_extra': ['AVG(Week amount)'],
                'tooltip': ['Metric', 'Comparison', 'AVG(This week)', 'AVG(Average)', 'AVG(Gap)', 'AVG(Beyond range)'],
                'mark_style': {'size': '1.6', 'mark-labels-show': 'true', 'mark-labels-cull': 'false'}}])
    editor.configure_custom_label('Weekly answers', [{'field': 'Answer'}, {'text': '\n'}, {'field': 'AVG(Week amount)'}])
    editor.configure_worksheet_style('Weekly answers', hide_col_field_labels=True, hide_row_field_labels=True,
                                     pane_cell_style={'text-align': 'center', 'vertical-align': 'center'})
    for sheet, baseline in (('Usual KPIs', 'Usual'), ('Prior-year KPIs', 'Last year')):
        first, second = ('AVG(Average amount)', 'AVG(Change amount)') if baseline == 'Usual' else ('AVG(Change amount)', 'AVG(Average amount)')
        editor.add_worksheet(sheet)
        editor.configure_layered_chart(sheet, columns=['Metric'], filters=tiles + [{'column': 'Comparison', 'values': [baseline]}],
            **sort_metrics, panes=[{'mark_type': 'Shape', 'label': first, 'label_extra': [second, 'Range note'],
                'tooltip': ['Comparison', 'AVG(Average)', 'AVG(Gap)', 'AVG(Beyond range)'],
                'mark_style': {'mark-transparency': '0', 'has-stroke': 'false', 'mark-labels-show': 'true', 'mark-labels-cull': 'false'}}])
        editor.configure_custom_label(sheet, [
            {'field': first, 'fontsize': 11, 'bold': True}, {'text': '\nvs avg ', 'fontsize': 9},
            {'field': second, 'fontsize': 9}, {'text': '\n'}, {'field': 'Range note', 'fontsize': 9, 'bold': True}])
        editor.configure_worksheet_style(sheet, hide_col_field_labels=True, hide_table_dividers=True,
                                         pane_cell_style={'text-align': 'center', 'vertical-align': 'center'})
    for metric in ('Sales', 'Profit'):
        select = chosen + [{'column':'Metric','values':[metric]}]
        bar = metric + ' · preceding weeks'
        chart(editor, bar, 'Bar', columns=['Chart week'], rows=['AVG(This year)'], color='Current bar', color_map=paint,
              filters=select + [{'column':'Comparison','values':['Usual']}], tooltip=['Chart week','Tile','AVG(This year)','AVG(Bar reference)','AVG(Usual average)','AVG(Usual lower)','AVG(Usual upper)'])
        editor.add_reference_line(bar, axis_field='AVG(This year)', value_field='AVG(Usual average)', formula='average',
                                  scope='per-cell', label_type='none', probability=None)
        editor.add_reference_band(bar, axis_field='AVG(This year)', lower_field='AVG(Usual lower)', upper_field='AVG(Usual upper)', scope='per-cell', fill_color='#dbe5ef')
        line = metric + ' · this and last year'
        editor.add_worksheet(line)
        editor.configure_layered_chart(line, columns=['Chart week'], rows=['AVG(This year)','AVG(Last year)'], panes=[
            dict(axis='AVG(This year)', mark_type='Line', color='Current series', color_map={'This year':'#2063b0'}),
            dict(axis='AVG(Last year)', mark_type='Line', color='Prior series', color_map={'Last year':'#a83634'}, tooltip=['AVG(Average)','AVG(Range upper)','AVG(Range lower)'])],
            filters=select + [{'column':'Comparison','values':['Last year']}, {'column':'In line window','values':[True]}])
        for view in (bar, line):
            editor.configure_worksheet_style(view, hide_col_field_labels=True, hide_axes=True,
                hide_gridlines=True, hide_zeroline=True, hide_table_dividers=True,
                label_formats=[{'field': 'Chart week', 'display': 'false'}])
        editor.add_reference_line(line, axis_field='AVG(Last year)', value_field='AVG(Average)', formula='average', scope='per-pane', pane_index=1, label_type='none', probability=None)
        editor.add_reference_band(line, axis_field='AVG(Last year)', lower_field='AVG(Range lower)', upper_field='AVG(Range upper)', scope='per-pane', pane_index=1, fill_color='#eccbc6')
    chart(editor, 'Weekly audit', 'Text', rows=['Week start','Metric','Comparison'], label='AVG(This week)',
          label_extra=['AVG(Average)','AVG(Sample SD)','AVG(Gap)','AVG(Beyond range)','Answer'], filters=[{'column':'Tile','values':[True]}])
    dashboard(editor, 420, 1000, [heading('Weekly Check-in Dashboard', 2300, 1000, 95400, 5100, 21),
              dict(type='paramctrl', parameter='Selected week', mode='dropdown', absolute=position(2400, 6050, 95200, 6000)),
              zone('Weekly answers', 2300, 12500, 95400, 13200, title=False),
              heading('Was this week better than usual?', 2500, 27700, 95000, 4100, 13),
              heading('Previous 13 weeks, excluding this week', 2500, 31300, 95000, 2800, 9),
              zone('Usual KPIs', 2300, 34800, 95400, 9100, title=False),
              zone('Sales · preceding weeks', 2300, 45300, 46300, 13600, title=False),
              zone('Profit · preceding weeks', 51400, 45300, 46300, 13600, title=False),
              heading('Line = usual average     Band = ±1 SD', 2500, 58900, 95000, 2200, 8),
              heading('Was it better than the same time last year?', 2500, 61200, 95000, 4100, 13),
              heading('Compared with the same 13 weeks last year', 2500, 65000, 95000, 2800, 9),
              zone('Prior-year KPIs', 2300, 68700, 95400, 8400, title=False),
              zone('Sales · this and last year', 2300, 78500, 46300, 12800, title=False),
              zone('Profit · this and last year', 51400, 78500, 46300, 12800, title=False),
              heading('This year (blue)     Last year (red)', 2500, 91500, 95000, 2250, 9),
              heading('Gray line = last year’s average     Band = ±1 SD', 2500, 94000, 95000, 2250, 8),
              heading('Workout Wednesday 2026 · Week 40', 2500, 96600, 95000, 2300, 9)])


def locked_input():
    info, = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))['extracted_data']
    path = HERE / info['file']
    if path.stat().st_size != info['bytes'] or sha256(path.read_bytes()).hexdigest() != info['sha256']:
        raise ValueError('锁定 Hyper 的大小或 SHA-256 不符')
    return path


def table(connection, columns):
    return next(name for name in connection.catalog.get_table_names('Extract')
                if set(columns) <= {column.name.unescaped for column in connection.catalog.get_table_definition(name).columns})


def position(x, y, width, height):
    return dict(x=x, y=y, w=width, h=height)


def zone(name, x, y, w, h, *, title=True, fit='entire'):
    return dict(type='worksheet', name=name, fit=fit, show_title=title, absolute=position(x, y, w, h))


def heading(text, x, y, w, h, size=20):
    return dict(type='text', text=text, font_size=size, font_color='#203749', absolute=position(x, y, w, h))


def chart(editor, name, kind, **kwargs):
    editor.add_worksheet(name)
    editor.configure_chart(name, mark_type=kind, **kwargs)
    editor.configure_worksheet_style(name, hide_gridlines=True, hide_zeroline=True)


def dashboard(editor, width, height, zones):
    editor.add_dashboard(DASH, width, height, layout=dict(type='container', direction='floating', children=zones))
    editor.enable_automatic_phone_layout(
        DASH, worksheet_height=220,
        text_replacements={
            'Weekly Check-in Dashboard': 'Weekly Check-in',
            'Was it better than the same time last year?': 'Better than last year?',
            'Gray line = last year’s average     Band = ±1 SD': 'Line = prior average     Band = ±1 SD',
        },
        titled_worksheets=[
            'Sales · preceding weeks', 'Profit · preceding weeks',
            'Sales · this and last year', 'Profit · this and last year',
        ],
    )
    editor.set_active_dashboard(DASH)


def materialize(path):
    types = {'text': SqlType.text(), 'int': SqlType.big_int(), 'float': SqlType.double(), 'bool': SqlType.bool()}
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, str(locked_input())) as source:
            fields, rows = derive(source)
        columns = [TableDefinition.Column(name, types[kind]) for name, kind in fields]
        definition = TableDefinition(TableName('Extract', 'Extract'), columns)
        with Connection(process.endpoint, str(path), CreateMode.CREATE_AND_REPLACE) as destination:
            destination.catalog.create_schema('Extract')
            destination.catalog.create_table(definition)
            with Inserter(destination, definition) as insert:
                insert.add_rows(rows)
                insert.execute()


def build():
    if (HERE / 'evidence/batch-ready.json').is_file():
        raise RuntimeError('案例工作簿已冻结')
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='build-', dir=OUTPUT.parent) as directory:
        path = Path(directory)
        extract = path / 'case-marks.hyper'
        materialize(extract)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(extract))
        views(editor)
        candidate = path / OUTPUT.name
        editor.save(candidate)
        candidate.replace(OUTPUT)
    return OUTPUT


if __name__ == '__main__':
    print(build())
