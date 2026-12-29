"""Check the packaged replica and independently query the original locked extracts."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree
from tableauhyperapi import Connection, HyperProcess, TableName, Telemetry
from cwtwb.validator import validate_against_schema

CASE = Path(__file__).resolve().parent
DASHBOARD = "2025_01_29_WW05_Spatial_Parameters"
TABLE = '"Extract"."Extract"'
SPATIAL_PARAMETER = '_.fcp.SpatialParameters.true...column'
COORDINATE = re.compile(rb'[,()]+')


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_packaged_extracts(archive, records):
    extracts = {}
    for record in records:
        name = Path(record['file']).name
        info = archive.getinfo(name)
        assert info.file_size == record['bytes']
        with archive.open(info) as source:
            assert file_digest(source, 'sha256').hexdigest() == record['sha256']
        extracts[name] = {'sha256': record['sha256'], 'bytes': info.file_size,
                          'compressed_bytes': info.compress_size, 'byte_identical_to_locked_input': True}
    return extracts


def geographic_range(connection):
    min_x = min_y = float('inf')
    max_x = max_y = float('-inf')
    vertices = 0
    with connection.execute_query(f'SELECT CAST("Geometry" AS TEXT) FROM {TABLE}', text_as_bytes=True) as rows:
        for (geometry,) in rows:
            points = [part.split() for part in COORDINATE.split(geometry)[1:] if part.strip()]
            assert points
            longitudes, latitudes = zip(*((float(x), float(y)) for x, y in points))
            min_x, max_x = min(min_x, min(longitudes)), max(max_x, max(longitudes))
            min_y, max_y = min(min_y, min(latitudes)), max(max_y, max(latitudes))
            vertices += len(points)
    return {'longitude': [min_x, max_x], 'latitude': [min_y, max_y], 'vertices': vertices}


def input_stats(records):
    with TemporaryDirectory(dir=CASE / "outputs") as log_dir, HyperProcess(
        Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_dir": log_dir},
    ) as hyper:
        with Connection(hyper.endpoint, CASE / records[0]["file"]) as districts:
            definition = districts.catalog.get_table_definition(TableName('Extract', 'Extract'))
            assert [(field.name.unescaped, str(field.type)) for field in definition.columns] == [
                ('STATENAME', 'TEXT'), ('LEA_NAME', 'TEXT'), ('Geometry', 'TABLEAU.TABGEOGRAPHY'),
            ]
            layout = districts.execute_list_query(
                f'SELECT "STATENAME", COUNT(*), COUNT(DISTINCT "LEA_NAME") FROM {TABLE} GROUP BY 1 ORDER BY 1'
            )
            by_state = {name: (rows, names) for name, rows, names in layout}
            assert len(by_state) == 54
            assert sum(rows for rows, _ in by_state.values()) == 13239
            assert by_state["WASHINGTON"] == (295, 295)
            assert by_state["OREGON"] == (196, 196)
            wkt = 'CAST("Geometry" AS TEXT)'
            invalid, max_length, roundtrip_equal = districts.execute_list_query(f'''
                SELECT COUNT(*) FILTER (WHERE {wkt} IS NULL OR
                    ({wkt} NOT LIKE 'POLYGON(%' AND {wkt} NOT LIKE 'MULTIPOLYGON(%')),
                    MAX(LENGTH({wkt})),
                    COUNT(*) FILTER (WHERE CAST({wkt} AS TABLEAU.TABGEOGRAPHY) = "Geometry")
                FROM {TABLE}
            ''')[0]
            assert invalid == 0 and roundtrip_equal == 13239, (invalid, roundtrip_equal)
            district_range = geographic_range(districts)
        with Connection(hyper.endpoint, CASE / records[1]["file"]) as schools:
            definition = schools.catalog.get_table_definition(TableName('Extract', 'Extract'))
            assert [(field.name.unescaped, str(field.type)) for field in definition.columns] == [
                ('NAME', 'TEXT'), ('Geometry', 'TABLEAU.TABGEOGRAPHY'),
            ]
            rows, names, points = schools.execute_list_query(f'''
                SELECT COUNT(*), COUNT(DISTINCT "NAME"),
                    COUNT(*) FILTER (WHERE CAST("Geometry" AS TEXT) LIKE 'POINT(%')
                FROM {TABLE}
            ''')[0]
            assert (rows, names, points) == (100682, 88667, 100682)
            school_range = geographic_range(schools)
    assert district_range == {'longitude': [-179.1685663, 179.748709], 'latitude': [-14.5486921, 71.3896099],
                              'vertices': 18968390}
    assert school_range == {'longitude': [-176.6403469, -66.9885634], 'latitude': [19.0611615, 71.3003367],
                            'vertices': 100682}
    return {"states": len(by_state), "district_rows": 13239, "washington_districts": 295,
            "oregon_districts": by_state["OREGON"][1], "schools": rows, "unique_school_names": names,
            "district_geographies_equal_after_wkt_roundtrip": roundtrip_equal, "max_district_wkt_chars": max_length,
            "geographic_ranges": {"districts": district_range, "schools": school_range}}


def check_workbook(root, members):
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema
    assert root.xpath('./datasources/datasource//connection[@class="hyper"]/@dbname') == members
    dashboard, = root.xpath('./dashboards/dashboard')
    assert dashboard.get('name') == DASHBOARD
    assert dict(dashboard.find('size').attrib) == {'minwidth': '1000', 'maxwidth': '1000', 'minheight': '800', 'maxheight': '800', 'sizing-mode': 'fixed'}
    assert root.xpath('./windows/window[@class="dashboard"][@maximized="true"]/@name') == [DASHBOARD]
    state, schools = root.xpath('./worksheets/worksheet')
    assert (state.get('name'), schools.get('name')) == ('State', 'District')
    state_filter, = state.xpath('./table/view/filter')
    assert '[none:STATENAME:nk]' in state_filter.get('column')
    assert state_filter.get('class') == 'categorical'
    assert state_filter.xpath('./groupfilter/@member') == ['"WASHINGTON"']
    control, = dashboard.xpath('./zones//zone[@type-v2="filter"]')
    assert (control.get('name'), control.get('mode'), control.get('show-all'), control.get('param')) == (
        'State', 'dropdown', 'false', state_filter.get('column'))
    state_zone, = dashboard.xpath('./zones//zone[@name="State"][@show-title="false"]')
    school_zone, = dashboard.xpath('./zones//zone[@name="District"]')
    assert state_zone.getparent() is school_zone.getparent() and state_zone.getparent().get('param') == 'horz'
    assert state_zone.get('hidden-by-user') is None and school_zone.get('hidden-by-user') == 'true'
    assert int(state_zone.get('x')) + int(state_zone.get('w')) == int(school_zone.get('x'))
    hidden, = root.xpath('./datagraph/graph/nodes/dashboard-zone-visibility-node')
    assert hidden.get('zone-id') == school_zone.get('id')
    visibility_node, = root.xpath('./datagraph/graph/nodes/single-value-field-node')
    assert root.xpath('./datagraph/graph/edges/edge/@from') == [visibility_node.get('value-output-guid')]
    assert root.xpath('./datagraph/graph/edges/edge/@to') == [hidden.get('visibility-input-guid')]
    districts_ds, schools_ds = root.xpath('./datasources/datasource[.//connection[@class="hyper"]]')
    for sheet, datasource, mark, detail in (
        (state, districts_ds, 'Multipolygon', 'LEA_NAME'),
        (schools, schools_ds, 'Circle', 'NAME'),
    ):
        pane, = sheet.xpath('./table/panes/pane[encodings/geometry]')
        assert pane.find('mark').get('class') == mark
        prefix = f"[{datasource.get('name')}]"
        metadata, = datasource.xpath('.//metadata-record[remote-name="Geometry"]')
        assert [metadata.findtext(tag) for tag in ('remote-type', 'local-type', 'aggregation')] == ['128', 'spatial', 'Collect']
        geometry, = sheet.xpath('./table/view/datasource-dependencies/column[@name="[Geometry]"]')
        assert geometry.get('datatype') == 'spatial' and geometry.find('calculation') is None
        assert pane.find('encodings/geometry').get('column') == f'{prefix}.[clct:Geometry:nk]'
        assert pane.xpath('./encodings/lod/@column') == [
            f'{prefix}.[clct:Geometry:nk]', f'{prefix}.[none:{detail}:nk]',
        ]
        assert pane.find('encodings/geometry').get('column') == pane.find('encodings/lod').get('column')
        assert sheet.findtext('./table/rows') == f'{prefix}.[Latitude (generated)]'
        assert sheet.findtext('./table/cols') == f'{prefix}.[Longitude (generated)]'
        assert sheet.xpath('.//format[@attr="map-style"]/@value') == ['dark']
        tooltip, = pane.findall('customized-tooltip')
        assert f'[none:{detail}:nk]' in ''.join(tooltip.itertext())
    assert root.find('./document-format-change-manifest/_.fcp.SpatialParameters.true...SpatialParameters') is not None
    params, = root.xpath(f'./datasources/datasource[@name="Parameters"]/{SPATIAL_PARAMETER}')
    assert (params.get('datatype'), params.get('type'), params.get('value'), params.get('param-domain-type')) == (
        'spatial', 'nominal', 'POINT EMPTY', 'any')
    assert params.find('calculation').get('formula') is None
    parameter = f'[Parameters].{params.get("name")}'
    action, = root.xpath('./actions/edit-parameter-action')
    assert action.find('activation').get('type') == 'on-select'
    assert action.find('source').get('worksheet') == 'State'
    assert action.find('agg-type').get('_.fcp.SpatialParameters.true...type') == 'collect'
    assert action.find('agg-type').get('_.fcp.SpatialParameters.false...type') == 'sum'
    assert dict(action.find('clear-option').attrib) == {
        'type': 'assign-fixed-value', 'value': 'g:GEOGRAPHY()',
    }
    assert action.xpath('./params/param[@name="target-parameter"]/@value') == [parameter]
    district_name = districts_ds.get('name')
    assert action.xpath('./params/param[@name="source-field"]/@value') == [
        f'[{district_name}].[clct:Geometry:nk]'
    ]
    assert not root.xpath('.//calculation[contains(@formula, "RAWSQL_") or contains(@formula, "PARSE_WKT")]')
    district_selected = districts_ds.xpath('./column[@caption="District Selected"]')[0]
    assert visibility_node.get('fieldname') == f"[{district_name}].{district_selected.get('name')}"
    school_fields = {column.get('caption'): (column.get('name'), column.find('calculation').get('formula'))
                     for column in schools_ds.xpath('./column[calculation]')}
    assert district_selected.find('calculation').get('formula') == f'NOT ISNULL({parameter})'
    intersects, formula = school_fields['School Intersects District']
    assert formula == f'INTERSECTS({parameter}, [Geometry])'
    for view in (state.find('./table/view'), schools.find('./table/view'), dashboard):
        dependencies = view.xpath(f'./datasource-dependencies[@datasource="Parameters"]/{SPATIAL_PARAMETER}')
        assert len(dependencies) == 1 and dependencies[0].get('name') == params.get('name')
        assert dependencies[0].get('value') is None
    assert schools.xpath('./table/view/filter/@column') == [
        f"[{schools_ds.get('name')}].[none:{intersects[1:-1]}:nk]"
    ]
    assert schools.xpath('./table/view/filter/groupfilter/@member') == ['true']
    assert schools.xpath('.//format[@attr="enabled"][@id="road-street"]/@value') == ['true']
    return schema.compatibility_warnings


def verify(package=CASE / 'outputs/replicated-workbook.twbx'):
    lock = CASE / 'inputs/source-lock.json'
    records = json.loads(lock.read_bytes())['extracted_data']
    assert len(records) == 2
    for record in records:
        local = CASE / record['file']
        assert local.stat().st_size == record['bytes'] and digest(local) == record['sha256']
    with ZipFile(package) as archive:
        names = [Path(record['file']).name for record in records]
        assert sorted(archive.namelist()) == sorted(['replicated-workbook.twb', *names])
        root = etree.fromstring(archive.read('replicated-workbook.twb'), etree.XMLParser(resolve_entities=False, no_network=True))
        warnings = check_workbook(root, names)
        staged = check_packaged_extracts(archive, records)
    return {"sha256": digest(package), "bytes": package.stat().st_size,
            "lock_sha256": digest(lock), **input_stats(records),
            "staged_extracts": staged,
            "schema_compatibility_warnings": warnings,
            "passed": ["w05-inputs", "w05-default-structure", "w05-controls-structure"],
            "pending": ["w05-desktop", "w05-single-select", "w05-clear", "w05-state-change", "w05-export-review",
                        "w05-native-multi-select"]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=CASE / 'outputs/replicated-workbook.twbx')
    print(json.dumps(verify(parser.parse_args().output), ensure_ascii=False, indent=2))
