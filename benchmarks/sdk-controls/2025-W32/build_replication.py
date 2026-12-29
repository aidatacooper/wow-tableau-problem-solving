"""Build the W32 district viewport and school map from the two locked native extracts."""
from hashlib import file_digest, sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Name, Telemetry

CASE = Path(__file__).resolve().parent
VIEW = '2025_08_06_WW32_Dynamic_Spatial_Parameters'
SCHOOLS = 'federated_1jy237q0fmuo2e1brj1mk1.hyper'
DISTRICTS = 'federated_1ysmmh31abw6uq11c29c80.hyper'
LOCK_SHA = '7d003eb0976682ce534a0e5dc87afe6dc28853007060268ac5b55784f99bc4d9'
PARAMETER = 'pViewport'
GEOMETRY = 'COLLECT(Geometry)'


def initial_viewport():
    # The saved opening extent samples each parallel at 16 intervals. A single
    # long great-circle edge would enclose a different area near Alaska.
    longitudes = (-141.4800644, -136.1621932, -130.844322, -125.5264509, -120.2085797,
                  -114.8907085, -109.5728373, -104.2549661, -98.9370949, -93.6192238,
                  -88.3013526, -82.9834814, -77.6656102, -72.347739, -67.0298678,
                  -61.7119967, -56.3941255)
    north, south = 61.0841878, 12.3289425
    ring = [(longitudes[0], north), *((x, south) for x in longitudes),
            *((x, north) for x in reversed(longitudes))]
    return 'POLYGON((' + ', '.join(f'{x} {y}' for x, y in ring) + '))'


def locked_inputs():
    lock_bytes = (CASE / 'inputs/source-lock.json').read_bytes()
    if sha256(lock_bytes).hexdigest() != LOCK_SHA:
        raise ValueError('The W32 input lock changed')
    lock = json.loads(lock_bytes)
    records = {r['file']: r for r in lock['extracted_data']}
    if lock['source_workbook_used_by_builder'] is not False or set(records) != {f'inputs/{n}' for n in (DISTRICTS, SCHOOLS)}:
        raise ValueError('Unexpected W32 inputs')
    for relative, record in records.items():
        path = CASE / relative
        with path.open('rb') as stream:
            if path.stat().st_size != record['bytes'] or file_digest(stream, 'sha256').hexdigest() != record['sha256']:
                raise ValueError(f'Input lock mismatch for {relative}')
    return CASE / 'inputs' / DISTRICTS, CASE / 'inputs' / SCHOOLS


def repack(endpoint, source, target, order_by):
    database = Name(target.stem)
    table = '"Extract"."Extract"'
    with Connection(endpoint, target, CreateMode.CREATE) as connection:
        connection.execute_command(f'CREATE SCHEMA {database}."Extract"')
        connection.catalog.attach_database(source, 'locked')
        connection.execute_command(
            f'CREATE TABLE {database}.{table} AS SELECT * FROM "locked".{table} ORDER BY {order_by}'
        )


def build():
    districts, schools = locked_inputs()
    output = CASE / 'outputs/replicated-workbook.twbx'
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='repacked-', dir=output.parent) as folder:
        stage = Path(folder)
        compact_districts, compact_schools = stage / districts.name, stage / schools.name
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_dir': folder}) as engine:
            repack(engine.endpoint, districts, compact_districts, '1, 2')
            repack(engine.endpoint, schools, compact_schools, '1')
        build_workbook(compact_districts, compact_schools, output)
    return output


def build_workbook(districts, schools, output):
    editor = TWBEditor('')
    if not callable(getattr(editor, 'bind_map_viewport_parameter', None)):
        raise RuntimeError('W32 requires the public TWBEditor.bind_map_viewport_parameter API')
    editor.set_hyper_connection(str(districts))
    editor.add_parameter(PARAMETER, datatype='spatial', domain_type='any', default_value=initial_viewport(),
                         internal_name='[Parameter 1]')
    editor.add_worksheet('District')
    editor.configure_chart('District', mark_type='Map', geographic_field=GEOMETRY, map_layer_mode='native', map_layers=[{
        'name': 'School district boundaries', 'geometry': GEOMETRY, 'mark_type': 'Multipolygon',
        'detail': [GEOMETRY, 'LEA_NAME', 'LEAID', 'STATENAME'], 'mark_color': '#4e79a7',
        'has_stroke': True, 'stroke_color': '#192531',
    }])
    editor.configure_worksheet_style('District', map_style={'map_style': 'dark', 'washout': 0},
        axis_style={'encodings': [
            {'field': 'Longitude (generated)', 'class': '0', 'scope': 'cols', 'projection': 'EPSG:3857',
             'range-type': 'fixed', 'min': '24972101.197392218', 'max': '33150678.115996417'},
            {'field': 'Latitude (generated)', 'class': '0', 'scope': 'rows', 'projection': 'EPSG:3857',
             'range-type': 'fixed', 'min': '1383167.2511485007', 'max': '8645179.6327494122'},
        ]})
    editor.configure_custom_tooltip('District', [{'field': 'LEA_NAME', 'bold': True}, {'text': '\n'},
                                                {'field': 'STATENAME'}, {'text': ' · '}, {'field': 'LEAID'}], pane_index=1)

    editor.add_hyper_datasource('Schools', str(schools))
    editor.add_calculated_field('Filter View', 'INTERSECTS([Parameters].[Parameter 1], [Geometry])',
                                datatype='boolean', role='dimension', field_type='nominal')
    editor.add_worksheet('Schools')
    editor.configure_chart('Schools', mark_type='Map', geographic_field=GEOMETRY, map_layer_mode='native', map_layers=[{
        'name': 'School locations', 'geometry': GEOMETRY, 'mark_type': 'Circle', 'detail': [GEOMETRY, 'NAME'],
        'mark_color': '#555555', 'has_stroke': True, 'stroke_color': '#e6e6e6', 'mark_size_value': '0.34',
    }], filters=[{'column': 'Filter View', 'values': [True], 'ui_domain': 'database'}])
    editor.configure_worksheet_style('Schools', map_style={'map_style': 'dark', 'washout': 0})
    editor.configure_custom_tooltip('Schools', [{'field': 'NAME', 'bold': True}], pane_index=1)

    editor.add_dashboard(VIEW, width=1800, height=800, layout={
        'type': 'container', 'direction': 'vertical', 'children': [
            {'type': 'text', 'text': 'School districts and school locations', 'font_size': '20', 'bold': True, 'fixed_size': 45},
            {'type': 'container', 'direction': 'horizontal', 'children': [
                {'type': 'worksheet', 'name': 'District', 'show_title': True, 'fit': 'entire'},
                {'type': 'worksheet', 'name': 'Schools', 'show_title': True, 'fit': 'entire'},
            ]},
        ],
    })
    editor.bind_map_viewport_parameter(VIEW, 'District', PARAMETER)
    editor.set_active_dashboard(VIEW)
    editor.save(output)


if __name__ == '__main__':
    print(build())
