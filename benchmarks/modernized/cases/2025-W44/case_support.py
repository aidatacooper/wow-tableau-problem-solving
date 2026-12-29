from pathlib import Path
from tempfile import TemporaryDirectory
import json
from hashlib import file_digest
from math import asin, cos, radians, sin, sqrt

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

CASE = Path(__file__).resolve().parent
LOCK = CASE / 'inputs/source-lock.json'
PACKAGE = CASE / 'outputs/replicated-workbook.twbx'
TABLE = TableName('Extract', 'Extract')


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def inputs():
    records = json.loads(LOCK.read_bytes())['extracted_data']
    for row in records:
        path = CASE / row['file']
        assert path.stat().st_size == row['bytes'] and digest(path) == row['sha256']
    return [CASE / row['file'] for row in records if Path(row['file']).suffix == '.hyper']


def hyper_process(folder):
    return HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_dir': str(folder)})


def write_table(endpoint, target, columns, rows):
    types = {'text': SqlType.text, 'real': SqlType.double, 'int': SqlType.big_int, 'bool': SqlType.bool}
    definition = TableDefinition(TABLE, [TableDefinition.Column(name, types[kind]()) for name, kind in columns])
    with Connection(endpoint, target, CreateMode.CREATE) as db:
        db.catalog.create_schema('Extract')
        db.catalog.create_table(definition)
        with Inserter(db, definition) as inserter:
            inserter.add_rows(rows)
            inserter.execute()


def haversine(lat1, lon1, lat2, lon2, radius):
    if None in (lat1, lon1, lat2, lon2):
        return None
    a, b = radians(lat1), radians(lat2)
    value = sin((b-a)/2)**2 + cos(a)*cos(b)*sin(radians(lon2-lon1)/2)**2
    return 2*radius*asin(min(1.0, sqrt(max(0.0, value))))


def calc(editor, name, formula, datatype='real', dimension=False):
    nominal = dimension or datatype in ('boolean', 'string', 'spatial')
    editor.add_calculated_field(name, formula, datatype=datatype, role='dimension' if dimension or datatype in ('boolean', 'string') else 'measure',
                                field_type='nominal' if nominal else 'quantitative', validate_formula=False)


def add_map(editor, name, layers, filters=None):
    editor.add_worksheet(name)
    editor.configure_chart(name, mark_type='Map', geographic_field=layers[0]['geometry'], map_layer_mode='native',
                           map_layers=layers, filters=filters)
    editor.configure_worksheet_style(name, map_style={'map_style': 'light', 'washout': 0.25})


def sheet(name, **options):
    return {'type': 'worksheet', 'name': name, 'fit': 'entire', **options}


def heading(text):
    return {'type': 'text', 'text': text, 'fixed_size': 45, 'font_size': '20', 'bold': True, 'font_color': '#21334b'}


def layout(*children, direction='vertical', **options):
    return {'type': 'container', 'direction': direction, 'children': list(children), **options}


def dashboard(editor, name, width, height, title, *children):
    editor.add_dashboard(name, width=width, height=height, layout=layout(heading(title), *children))
    editor.set_active_dashboard(name)


def param(name):
    return {'type': 'paramctrl', 'parameter': name, 'caption': name, 'mode': 'dropdown', 'fixed_size': 36}


def choice(editor, name, values, default):
    editor.add_parameter(name, datatype='string', default_value=default, domain_type='list', allowed_values=values)


def select(editor, dash, name, field, parameter, clear=None):
    clearing = {} if clear is None else {'clear_behavior': 'set-value', 'clear_value': 's:LROOT:'+clear}
    editor.add_dashboard_action(dash, 'parameter', source_sheet=name, source_field=field,
                                target_parameter=parameter, event_type='on-select', **clearing)


def layer(name, geometry, mark='Circle', **options):
    return {'name': name, 'geometry': geometry, 'mark_type': mark, **options}


def filtered(name):
    return [{'column': name, 'values': [True], 'ui_domain': 'database'}]
