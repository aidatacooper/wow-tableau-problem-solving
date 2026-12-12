"""Build the Paris 2024 medal dashboard from locked data and official icons."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
SHEET = 'Medal Unit Chart'
DASHBOARD = 'Paris Olympics 2024'
DEFAULT = 'Great Britain'
COLORS = {'Bronze': '#ce8451', 'Silver': '#b3b7b8', 'Gold': '#edc948'}


def build_extract(source, target):
    table = '"Extract"."Extract"'
    partition = 'PARTITION BY "Country", "Day"'
    ordering = '''ORDER BY CASE "Medal" WHEN 'Bronze' THEN 1 WHEN 'Silver' THEN 2 ELSE 3 END, "Event", "ID"'''
    query = f'''WITH medal AS (
        SELECT *, COUNT(*) OVER ({partition}) AS daily, ROW_NUMBER() OVER ({partition} {ordering}) AS slot
        FROM {table}
    ) SELECT *, CASE WHEN slot = daily THEN daily END AS label, MAX(daily) OVER () + 1 AS frame
        FROM medal ORDER BY "Country", "Day", slot'''
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, source) as db:
            source_columns = db.catalog.get_table_definition(next(iter(db.catalog.get_table_names('Extract')))).columns
            rows = db.execute_list_query(query)
        definition = TableDefinition(TableName('Extract', 'Extract'), [*source_columns, *[
            TableDefinition.Column(name, SqlType.big_int()) for name in
            ('Count Medals By Country Per Day', 'Medal Position', 'Label : Medal per Day', 'Frame End')]])
        with Connection(process.endpoint, target, CreateMode.CREATE) as db:
            db.catalog.create_schema('Extract')
            db.catalog.create_table(definition)
            with Inserter(db, definition) as inserter:
                inserter.add_rows(rows)
                inserter.execute()
    return {row[2] for row in rows}, rows[0][-1]


def chart(editor, frame_end, shapes):
    editor.add_worksheet(SHEET)
    day = 'AVG(Day)'
    slot = 'MIN(Medal Position)'
    daily = 'MIN(Count Medals By Country Per Day)'
    label = 'MIN(Label : Medal per Day)'
    frame = 'MIN(Frame End)'
    tooltip = ['ATTR(Country)', 'ATTR(Event Detail)', 'ATTR(Athlete)', 'ATTR(Notes)', daily, frame]
    detail = ['Medal', 'Event', 'Country', 'ID']
    editor.configure_layered_chart(SHEET, columns=[day, day], rows=[slot], axis_shelf='cols', panes=[
        {'axis': day, 'mark_type': 'Circle', 'color': 'Medal', 'color_map': COLORS, 'label': label,
         'detail_extra': detail, 'tooltip': tooltip},
        {'axis': day, 'mark_type': 'Shape', 'shape': 'Event', 'detail_extra': detail, 'tooltip': tooltip,
         'shape_map': {event: f'Olympic Sports/{Path(asset).name}' for event, asset in shapes.items()}},
    ], filters=[{'column': 'Country', 'values': [DEFAULT], 'ui_domain': 'database'}])
    editor.configure_worksheet_style(SHEET, hide_gridlines=True, hide_zeroline=True,
        hide_borders=True, hide_table_dividers=True, hide_row_field_labels=True, hide_col_field_labels=True,
        axis_style={
            'encodings': [
                {'field': day, 'scope': 'cols', 'class': index, 'range-type': 'fixed', 'min': '0.5', 'max': '16.5',
                 'major-origin': '1', 'major-spacing': '1', 'major-show': 'true' if index == '1' else 'false',
                 'minor-show': 'false', **({'fold': 'true', 'synchronized': 'true'} if index == '1' else {})}
                for index in ('0', '1')
            ] + [{'field': slot, 'scope': 'rows', 'class': '0', 'range-type': 'fixed', 'min': '0',
                  'max': str(frame_end + 1), 'reverse': 'true'}],
            'per_field': [{'field': day, 'scope': 'cols', 'class': index, 'attr': 'title', 'value': ''}
                        for index in ('0', '1')]
                    + [{'field': day, 'scope': 'cols', 'class': '1', 'attr': 'font-size', 'value': '12'},
                       {'field': slot, 'scope': 'rows', 'class': '0', 'attr': 'display', 'value': 'false'}],
        },
        panes_style={1: {
            'mark_style': {'size': '1.97', 'has-stroke': 'true', 'stroke-color': '#666666',
                           'mark-transparency': '126', 'mark-labels-show': 'true', 'mark-labels-cull': 'false'},
            'cell_style': {'text-align': 'center', 'vertical-align': 'bottom'},
            'datalabel_style': {'font-weight': 'bold', 'font-size': '12', 'color': '#000000', 'color-mode': 'user'},
        }, 2: {'mark_style': {'size': '1.97', 'mark-color': '#ffffff', 'mark-labels-show': 'false'}}})
    runs = [{'field': 'ATTR(Country)', 'bold': True}, {'text': '\n\nDay '}, {'field': day},
            {'text': ' | '}, {'field': 'Event'}, {'text': ' | '}, {'field': 'Medal'},
            {'text': '\n'}, {'field': 'ATTR(Event Detail)'}, {'text': '\n'},
            {'field': 'ATTR(Athlete)'}, {'text': ' '}, {'field': 'ATTR(Notes)'}]
    for pane in (0, 1):
        editor.configure_custom_tooltip(SHEET, runs, pane_index=pane)


def dashboard(editor):
    def text(value, font, alignment='0', **options):
        return {'type': 'text', 'runs': [{'text': value, 'font_size': str(font), 'font_color': '#242424',
                                          'font_alignment': alignment}], **options}

    title = {'type': 'text', 'runs': [
        {'text': 'Paris Olympics 2024 - What medals did each country win each day?', 'font_size': '19',
         'bold': True, 'font_color': '#222222'},
        {'text': '\n\nhover over a mark for more details', 'font_size': '10', 'italic': True, 'font_color': '#424242'},
    ]}
    country = {'type': 'filter', 'worksheet': SHEET, 'field': 'Country', 'mode': 'dropdown',
               'caption': 'Select Country', 'show_all': False, 'fixed_size': 183}
    editor.add_dashboard(DASHBOARD, width=1000, height=800, worksheet_names=[SHEET], layout={
        'type': 'container', 'direction': 'vertical', 'padding': 8, 'children': [
            {'type': 'container', 'direction': 'horizontal', 'fixed_size': 103, 'children': [title, country]},
            {'type': 'worksheet', 'name': SHEET, 'show_title': False, 'fit': 'entire'},
            {'type': 'container', 'direction': 'horizontal', 'fixed_size': 49, 'children': [
                text('CHALLENGE BY: Donna Coles', 9, fixed_size=326), text('#WOW2024  |  WEEK 37', 9, '1', fixed_size=307),
                text('DATA: Personally Curated\nICONS: iconsdb.com, iconshock.com', 9, '2'),
            ]},
            {'type': 'text', 'fixed_size': 32, 'runs': [{
                'text': 'https://workout-wednesday.com/2024w37tab/', 'font_alignment': '1', 'font_size': '10',
                'font_color': '#176b91',
                'hyperlink': 'tabdoc:load-url url="https://workout-wednesday.com/2024w37tab/"',
            }]},
        ],
    })
    editor.set_worksheet_hidden(SHEET)
    editor.set_active_dashboard(DASHBOARD)


def build(output):
    if version('cwtwb') != '0.28.0':
        raise RuntimeError('cwtwb 0.28.0 is required')
    lock = json.loads((HERE / 'inputs/source-lock.json').read_text('utf8'))
    source, = lock['extracted_data']
    assets = {}
    for record in [source, *lock['derived_data']]:
        path = HERE / record['file']
        if path.stat().st_size != record['bytes'] or sha256(path.read_bytes()).hexdigest() != record['sha256']:
            raise ValueError(f'Locked input changed: {path.name}')
        if path.suffix == '.png':
            assets[path.stem] = str(path)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        extract = Path(temporary) / 'Olympic Medals.hyper'
        events, frame_end = build_extract(HERE / source['file'], extract)
        exception = {'Modern Pentathlon': 'pentathlon', 'Rugby Sevens': 'rugby', 'Water Polo': 'waterpolo'}
        editor = TWBEditor('')
        editor.set_hyper_connection(str(extract))
        for name in ('Day', 'Medal Position', 'Label : Medal per Day'):
            editor.set_field_format(name, 'n0;-0')
        shapes = {
            event: assets[exception.get(event, event.lower().replace(' ', '_'))] for event in sorted(events)
        }
        chart(editor, frame_end, shapes)
        editor.set_shape_palette('Event', shapes, palette='Olympic Sports')
        dashboard(editor)
        temporary_output = Path(temporary) / output.name
        editor.save(temporary_output, validate=False)
        temporary_output.rename(output)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'outputs/replicated-workbook.twbx')
    print(build(parser.parse_args().output.resolve()))




