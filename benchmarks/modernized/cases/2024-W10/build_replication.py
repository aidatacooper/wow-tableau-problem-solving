"""Build native Tableau views from the locked ER visits and interval scaffold."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASH = 'Emergency Room Waits'
OVERVIEW = 'Waiting Patients'
DETAIL = 'Patient Detail'
AUDIT = 'Patient Intervals'
COUNT = 'COUNT(Patient ID)'
WAIT = 'SUM(Wait Minutes)'
HOUR = 'AVG(Slot Start Hour)'
DEFAULT_QUARTER = '2019-Q2'
DEFAULT_SLOT = '14:00–14:30'
PATIENT = ['Referral', 'Patient ID', 'Wait Start', 'Wait End']


def write_tables(path):
    """Project one row per visit and preserve the source interval offset table."""
    record, = json.loads((HERE / 'inputs/source-lock.json').read_bytes())['extracted_data']
    source = HERE / record['file']
    if hashlib.sha256(source.read_bytes()).hexdigest() != record['sha256']:
        raise ValueError('Input extract differs from its source lock')
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, source) as database:
            schema = {
                table: {col.name.unescaped for col in database.catalog.get_table_definition(table).columns}
                for table in database.catalog.get_table_names('Extract')
            }
            visits, = [name for name, columns in schema.items() if 'patient_id' in columns]
            offsets, = [name for name, columns in schema.items() if columns == {'Index','Range End'}]
        with Connection(process.endpoint, path, CreateMode.CREATE_AND_REPLACE) as db:
            db.catalog.attach_database(source, 'raw')
            db.execute_command('CREATE SCHEMA "waits"."Extract"')
            # Floor the arrival and advance departure to the *next* boundary,
            # even for an exact half-hour. The authored thresholds are 29, 59, ...
            db.execute_command(f'''
                CREATE TABLE "waits"."Extract"."Visits" AS
                SELECT patient_id AS "Patient ID", department_referral AS "Referral",
                       CAST(date_start AS text) AS "Wait Start", CAST(date_end AS text) AS "Wait End",
                       patient_waittime AS "Wait Minutes",
                       CAST(EXTRACT(YEAR FROM date_start) AS text) || '-Q' ||
                         CAST(EXTRACT(QUARTER FROM date_start) AS text) AS "Arrival Quarter",
                       CAST(EXTRACT(HOUR FROM date_start)*2 + FLOOR(EXTRACT(MINUTE FROM date_start)/30)
                         AS bigint) AS "First Half Hour",
                       CAST(DATEDIFF('minute',
                         DATE_TRUNC('hour',date_start) + FLOOR(EXTRACT(MINUTE FROM date_start)/30)*INTERVAL '30 minutes',
                         DATE_TRUNC('hour',date_end) + (FLOOR(EXTRACT(MINUTE FROM date_end)/30)+1)*INTERVAL '30 minutes')
                         AS bigint) AS "Elapsed Minutes"
                FROM "raw".{visits}''')
            db.execute_command(f'''
                CREATE TABLE "waits"."Extract"."Offsets" AS
                SELECT "Index" AS "Slot Offset", "Range End" FROM "raw".{offsets}''')
            return [row[0] for row in db.execute_list_query(
                'SELECT DISTINCT "Arrival Quarter" FROM "waits"."Extract"."Visits" ORDER BY 1')]


def interval_fields(editor):
    editor.add_calculated_field('Slot Index', '([First Half Hour] + [Slot Offset]) % 48',
                                datatype='integer', role='dimension', field_type='ordinal',
                                internal_name='[Slot Index]')
    editor.add_calculated_field('Slot Start Hour', '[Slot Index] / 2.0',
                                datatype='real', role='measure', field_type='quantitative',
                                internal_name='[Slot Start Hour]')

    def clock(index):
        return (f'RIGHT("0" + STR(INT({index} / 2)), 2) + ":" + '
                f'IIF({index} % 2 = 0, "00", "30")')
    interval = clock('[Slot Index]') + ' + "–" + ' + clock('(([Slot Index] + 1) % 48)')
    editor.add_calculated_field('Interval', interval, datatype='string', role='dimension',
                                field_type='nominal', internal_name='[Interval]')


def build_views(editor, quarters):
    editor.add_parameter('Select Quarter', 'string', DEFAULT_QUARTER, domain_type='list', allowed_values=quarters)
    editor.add_parameter('Selected Interval', 'string', DEFAULT_SLOT, domain_type='any')
    for name, formula in {
        'Quarter Applies': '[Arrival Quarter] = [Select Quarter]',
        'Selected Bar': '[Interval] = [Selected Interval]',
    }.items():
        editor.add_calculated_field(name, formula, datatype='boolean', role='dimension', field_type='nominal',
                                    internal_name=f'[{name}]')
    editor.add_calculated_field('Interval Patients', '{ FIXED [Arrival Quarter], [Interval] : COUNT([Patient ID]) }',
                                datatype='integer', role='measure', field_type='quantitative',
                                internal_name='[Interval Patients]')
    quarter_filter = {'column': 'Quarter Applies', 'values': [True]}
    slot_filter = {'column': 'Selected Bar', 'values': [True]}
    editor.configure_layered_chart(OVERVIEW, columns=[HOUR], rows=[COUNT], fold_axes=False, panes=[{
        'axis': COUNT, 'mark_type': 'Bar', 'label': COUNT, 'detail': 'Interval',
        'color': 'Selected Bar', 'tooltip': ['Interval', COUNT],
        'color_map': {'false': '#afbbc4', 'true': '#b43f46'},
        'mark_sizing': {'mark-sizing-setting': 'marks-scaling-on', 'mark-alignment': 'mark-alignment-left',
                        'use-custom-mark-size': True, 'custom-mark-size-in-axis-units': 0.5},
    }], filters=[quarter_filter])
    editor.configure_worksheet_style(OVERVIEW, hide_borders=True, hide_table_dividers=True,
        pane_mark_style={'size': '1.25', 'has-stroke': 'true', 'stroke-color': '#ffffff',
                         'mark-labels-show': 'true', 'mark-labels-cull': 'false'},
        pane_datalabel_style={'font-size': 8, 'color-mode': 'match'}, axis_style={'encodings': [
            {'field': HOUR, 'scope': 'cols', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': 24}],
            'per_field': [{'field': HOUR, 'scope': 'cols', 'class': 0, 'attr': 'title', 'value': 'Hour of day'},
                          {'field': COUNT, 'scope': 'rows', 'class': 0, 'attr': 'title', 'value': 'Patients'}]})
    for hour in range(0, 24, 4):
        editor.add_reference_band(OVERVIEW, axis_field=HOUR, lower_value=hour,
                                  upper_value=hour + 2, scope='per-table', fill_color='#f0f3f5')
    editor.set_worksheet_rich_title(OVERVIEW, [{'text': 'Patients waiting by half hour', 'fontsize': 15, 'bold': True}])
    editor.configure_custom_tooltip(OVERVIEW, [{'text': 'Time interval  '}, {'field': 'Interval'},
                                               {'text': '\nPatients waiting  '}, {'field': COUNT}])
    editor.configure_chart(DETAIL, mark_type='Bar', rows=PATIENT, columns=[WAIT], color=WAIT,
                           detail='MIN(Interval Patients)', filters=[quarter_filter, slot_filter],
                           sort_field='Patient ID', sort_descending=WAIT, tooltip=[*PATIENT, WAIT])
    editor.configure_worksheet_style(DETAIL, hide_borders=True, hide_table_dividers=True,
        axis_style={'per_field': [{'field': WAIT, 'scope': 'cols', 'class': 0, 'attr': 'title', 'value': 'Wait (minutes)'}]},
        color_style={'field': WAIT, 'palette': 'gray_10_0'})
    editor.set_worksheet_rich_title(DETAIL, [
        {'text': 'Patient detail   ', 'fontsize': 15, 'bold': True},
        {'text': '<[Parameters].[Selected Interval]>   ·   <MIN(Interval Patients)> patients', 'fontsize': 11}])
    editor.configure_custom_tooltip(DETAIL, [
        {'text': 'Patient  '}, {'field': 'Patient ID'}, {'text': '\nReferral  '}, {'field': 'Referral'},
        {'text': '\nWait start  '}, {'field': 'Wait Start'}, {'text': '\nWait end  '}, {'field': 'Wait End'},
        {'text': '\nWait  '}, {'field': WAIT}, {'text': ' minutes'}])
    editor.configure_chart(AUDIT, mark_type='Text', rows=['Arrival Quarter', 'Interval', *PATIENT],
                           label=WAIT, filters=[quarter_filter])


def build_dashboard(editor):
    def place(kind, x, y, w, h, **options):
        return {'type': kind, 'absolute': {'x': x, 'y': y, 'w': w, 'h': h}, **options}

    editor.add_dashboard(DASH, width=1000, height=800, worksheet_names=[OVERVIEW, DETAIL], layout={
        'type': 'container', 'direction': 'floating', 'children': [
            place('text', 1500, 1500, 76000, 9000, runs=[
                {'text': 'Emergency room waits\n', 'font_size': 23, 'bold': True, 'font_color': '#243441'},
                {'text': 'Select a half-hour bar to see the patients waiting during that interval.',
                 'font_size': 11, 'font_color': '#465966'}]),
            place('paramctrl', 81000, 2000, 17500, 7200, parameter='Select Quarter', mode='compact'),
            place('worksheet', 1500, 12000, 97000, 41200, name=OVERVIEW, show_title=True, fit='entire'),
            place('worksheet', 1500, 55000, 97000, 39700, name=DETAIL, show_title=True, fit='width'),
            place('text', 1500, 95200, 97000, 3500,
                  runs=[{'text': 'Workout Wednesday 2024 · Week 10   |   Challenge by Yoshitaka Arakawa   |   #RWFD Healthcare ER',
                         'font_size': 9, 'font_color': '#465966'}])
        ]})
    editor.add_dashboard_action(DASH, action_type='parameter', source_sheet=OVERVIEW, target_sheet=DETAIL,
                                source_field='Interval', target_parameter='Selected Interval', aggregation='attr',
                                caption='Select half-hour interval', clear_behavior='keep-current')
    for name in (OVERVIEW, DETAIL):
        editor.set_worksheet_hidden(name)
    editor.set_active_dashboard(DASH)


def build():
    if (HERE / 'evidence/batch-ready.json').exists():
        raise FileExistsError('Rebuild in an isolated case copy')
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary:
        extract = Path(temporary) / 'waits.hyper'
        quarters = write_tables(extract)
        editor = TWBEditor('')
        editor.clear_worksheets()
        editor.set_hyper_join_connection(
            str(extract), left='Visits', right='Offsets',
            conditions=[{'left':'Elapsed Minutes', 'op':'>=', 'right':'Range End'}],
        )
        interval_fields(editor)
        editor.clear_worksheets()
        for name in (OVERVIEW, DETAIL, AUDIT):
            editor.add_worksheet(name)
        build_views(editor, quarters)
        build_dashboard(editor)
        editor.save(OUTPUT)
    return OUTPUT


if __name__ == '__main__':
    print(build())
