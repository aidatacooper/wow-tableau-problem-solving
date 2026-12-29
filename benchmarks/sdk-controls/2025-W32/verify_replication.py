"""Independently verify W32's frozen native extracts, map graph, geographic fields and XSD."""
from bisect import bisect_right
from collections import Counter
from copy import deepcopy
from hashlib import file_digest, sha256
from io import BytesIO
import json
from math import cos, radians, tan
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from uuid import UUID
from zipfile import ZipFile

from cwtwb.validator import _patched_xsd_bytes, _resolve_schema_path, validate_against_schema
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, TableName, Telemetry

CASE = Path(__file__).resolve().parent
DASH = '2025_08_06_WW32_Dynamic_Spatial_Parameters'
SPATIAL = '_.fcp.SpatialParameters.true...'
VIEWPORT = '_.fcp.DynamicViewportParameter.true...'
FILES = {'District': 'federated_1ysmmh31abw6uq11c29c80.hyper', 'Schools': 'federated_1jy237q0fmuo2e1brj1mk1.hyper'}
FIELDS = {'District': ('STATENAME', 'LEAID', 'LEA_NAME'), 'Schools': ('NAME',)}
# Independently measured before this build on the locked W32 extracts.
MULTISETS = {'District': '2cf344f709b0a30adbf0526e4e356a7eda9d06035c7a40aa3c9be21b105f259e',
             'Schools': '954dceb6455e131946f6397f383b0c731a01c67c31773444d53cf1f35088744c'}
DEFAULT_SHA = '8c9f0da72049ec5cc797fe237481ef01c2fbb37114a3ad345a27b52b76b589a9'
GENERATED_ID = re.compile(rb'(?:hyper\.|federated\.)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
                          rb'|Calculation_[0-9A-F]{32}|\b[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}\b', re.I)
TABLE = TableName('Extract', 'Extract')


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def multiset_sha(rows):
    checksum = sha256()
    for row in sorted(json.dumps([key, count], ensure_ascii=False) for key, count in rows.items()):
        checksum.update(row.encode('utf-8') + b'\n')
    return checksum.hexdigest()


def check_wiring(root):
    dashboard, = root.xpath('dashboards/dashboard')
    assert dashboard.get('name') == DASH
    assert dashboard.xpath('zones//zone[@name]/@name') == ['District', 'Schools']
    assert root.xpath('windows/window[@class="dashboard" and @name=$dash]/viewpoints/viewpoint/zoom/@type', dash=DASH) == ['entire-view'] * 2
    assert root.xpath('worksheets/worksheet/@name') == ['District', 'Schools']
    bounds = root.xpath('worksheets/worksheet[@name="District"]/table/style/style-rule/encoding[@projection="EPSG:3857"]')
    assert [(axis.get('scope'), axis.get('field').split('.')[-1], axis.get('min'), axis.get('max'), axis.get('range-type'))
            for axis in bounds] == [
        ('cols', '[Longitude (generated)]', '24972101.197392218', '33150678.115996417', 'fixed'),
        ('rows', '[Latitude (generated)]', '1383167.2511485007', '8645179.6327494122', 'fixed'),
    ]
    assert not root.xpath('worksheets/worksheet[@name="Schools"]/table/style/style-rule/encoding[@projection]')
    manifest = root.find('document-format-change-manifest')
    for feature in ('DatagraphCoreV1', SPATIAL + 'SpatialParameters', VIEWPORT + 'DynamicViewportParameter'):
        assert len(manifest.findall(feature)) == 1
    parameters, = root.xpath('datasources/datasource[@name="Parameters"]')
    parameter, = parameters.findall(SPATIAL + 'column')
    assert [parameter.get(a) for a in ('caption', 'datatype', 'role', 'type', 'param-domain-type')] == ['pViewport', 'spatial', 'measure', 'nominal', 'any']
    assert parameter.find('calculation').attrib == {'class': 'tableau'}
    default = parameter.get('value')
    assert sha256(default.encode()).hexdigest() == DEFAULT_SHA
    ref = '[Parameters].' + parameter.get('name')
    assert len(root.xpath('datasources/datasource')) == 3
    assert not root.xpath('actions/* | .//calculation[contains(@formula,"PARSE_WKT") or contains(@formula,"RAWSQL_")]')

    sources = {}
    for sheet, member in FILES.items():
        source, = root.xpath('datasources/datasource[connection//connection[@class="hyper" and @dbname=$member]]', member=member)
        name = source.get('name')
        sources[sheet] = name
        assert source.xpath('connection//connection[@class="hyper"]/@dbname') == [member]
        metadata, = source.xpath('connection/metadata-records/metadata-record[remote-name="Geometry"]')
        assert [metadata.findtext(k) for k in ('remote-type', 'local-name', 'local-type', 'aggregation')] == ['128', '[Geometry]', 'spatial', 'Collect']
        assert metadata.find('collation') is None and metadata.find('attributes') is None
        assert source.xpath('.//relation/columns/column[@name="Geometry"]/@datatype') == ['spatial', 'spatial']
        table, = root.xpath('worksheets/worksheet[@name=$sheet]/table', sheet=sheet)
        assert table.find('view/mapsources/mapsource').get('name') == 'Tableau'
        assert table.findtext('rows') == f'[{name}].[Latitude (generated)]' and table.findtext('cols') == f'[{name}].[Longitude (generated)]'
        view = table.find('view')
        dep, = view.xpath('datasource-dependencies[@datasource=$name]', name=name)
        geometry, = dep.xpath('column[@name="[Geometry]"]')
        assert (geometry.get('datatype'), geometry.get('type'), geometry.get('role')) == ('spatial', 'nominal', 'measure') and len(geometry) == 0
        instance, = dep.xpath('column-instance[@column="[Geometry]"]')
        assert (instance.get('name'), instance.get('derivation')) == ('[clct:Geometry:nk]', 'Collect')
        pane, = table.xpath('panes/pane[encodings/geometry]')
        assert pane.find('mark').get('class') == ('Multipolygon' if sheet == 'District' else 'Circle')
        geo_ref = f'[{name}].[clct:Geometry:nk]'
        assert pane.find('encodings/geometry').get('column') == geo_ref
        assert set(pane.xpath('encodings/lod/@column')) == {geo_ref, *(f'[{name}].[none:{f}:nk]' for f in FIELDS[sheet])}
        if sheet == 'District':
            assert view.find('filter') is None and view.find('datasource-dependencies[@datasource="Parameters"]') is None
        else:
            copy, = view.xpath('datasource-dependencies[@datasource="Parameters"]/*')
            assert copy.tag == parameter.tag and dict(copy.attrib) == {k: v for k, v in parameter.attrib.items() if k != 'value'}
            assert copy.find('calculation').attrib == {'class': 'tableau'}
            formula = f'INTERSECTS({ref}, [Geometry])'
            physical, = source.xpath('column[@caption="Filter View"]')
            calc, = dep.xpath('column[@caption="Filter View"]')
            assert physical.get('name') == calc.get('name') and physical.get('datatype') == calc.get('datatype') == 'boolean'
            assert physical.find('calculation').get('formula') == calc.find('calculation').get('formula') == formula
            bound, = dep.xpath('column-instance[@column=$calc]', calc=calc.get('name'))
            assert bound.get('derivation') == 'None'
            filter_ref = f'[{name}].' + bound.get('name')
            selected, = view.findall('filter')
            option, = list(selected)
            assert selected.get('class') == 'categorical' and selected.get('column') == filter_ref
            assert (option.tag, option.get('function'), option.get('member'), option.get('level')) == ('groupfilter', 'member', 'true', bound.get('name'))
    assert len(set(sources.values())) == 2
    graph, = root.xpath('datagraph/graph')
    source, = graph.findall('nodes/' + VIEWPORT + 'map-viewport-node')
    sink, = graph.findall('nodes/' + VIEWPORT + 'parameter-sink-node')
    assert len(graph.find('nodes')) == 2 and sink.get('parameter-name') == ref
    assert source.get('dashboard-identifier') == dashboard.find('simple-id').get('uuid')
    assert [source.get('sheet-identifier')] == root.xpath('worksheets/worksheet[@name="District"]/simple-id/@uuid')
    edge, = graph.findall('edges/edge')
    assert dict(edge.attrib) == {'from': source.get('viewport-output-guid'), 'to': sink.get('input-guid')}
    subgraph = graph.find('properties/default-execution-subgraph-guid').get('value')
    ids = [subgraph, source.get('node-guid'), sink.get('node-guid'), *edge.attrib.values(), source.get('dashboard-identifier'), source.get('sheet-identifier')]
    assert len({UUID(value) for value in ids}) == len(ids)
    pairs = graph.findall('node-execution-subgraphs/pair')
    assert len(pairs) == 2 and {(p.get('node-guid'), p.get('execution-subgraph-guid')) for p in pairs} == {(n.get('node-guid'), subgraph) for n in (source, sink)}
    return default, {'source': dict(source.attrib), 'sink': dict(sink.attrib), 'edge': dict(edge.attrib), 'default_subgraph': subgraph,
                     'datasources': sources, 'school_filter': filter_ref, 'formula': formula, 'default_viewport_sha256': DEFAULT_SHA}


def check_xsd(root):
    raw = validate_against_schema(root)
    assert raw.schema_available and not raw.errors and raw.schema_version == '2026.1'
    projected = deepcopy(root)
    for node in projected.iter():
        if isinstance(node.tag, str) and node.tag.startswith((SPATIAL, VIEWPORT)):
            node.tag = node.tag.split('...')[-1]
    result = validate_against_schema(projected)
    assert result.schema_available and not result.errors
    assert all("Element 'workbook': Missing child element" in msg for msg in result.compatibility_warnings)
    # The published schema describes these opt-in features under their base names.
    # Test the complete projected graph against its actual group, including edge attributes.
    path = _resolve_schema_path(root.get('version'))
    xsd = etree.parse(BytesIO(_patched_xsd_bytes(path)), base_url=path.as_uri())
    ns = '{http://www.w3.org/2001/XMLSchema}'
    declaration = etree.SubElement(xsd.getroot(), ns + 'element', name='graph-test')
    etree.SubElement(etree.SubElement(declaration, ns + 'complexType'), ns + 'group', ref='Datagraph-Graph-G')
    graph_schema = etree.XMLSchema(xsd)
    wrapper = etree.Element('graph-test')
    wrapper.append(deepcopy(projected.find('datagraph/graph')))
    graph_schema.assertValid(wrapper)
    wrapper.find('graph/edges/edge').set('invalid-test-attribute', '1')
    assert not graph_schema.validate(wrapper)
    return {'schema_version': raw.schema_version, 'xsd_sha256': digest(path), 'strict_valid': raw.valid,
            'errors': raw.errors, 'compatibility_warnings': raw.compatibility_warnings,
            'projected_workbook_warnings': result.compatibility_warnings, 'projected_graph_strict_valid': True,
            'invalid_edge_attribute_rejected': True}


class Viewport:
    """Two sampled parallels and two meridians, joined by minor great-circle arcs."""
    def __init__(self, longitudes, south, north):
        self.x = longitudes
        self.latitudes = tan(radians(south)), tan(radians(north))
        self.segments = [((a + b) / 2, cos(radians((b - a) / 2))) for a, b in zip(longitudes, longitudes[1:])]

    def contains(self, lon, lat):
        if not self.x[0] <= lon <= self.x[-1]:
            return False
        mid, divisor = self.segments[min(bisect_right(self.x, lon) - 1, len(self.segments) - 1)]
        scale = cos(radians(lon - mid)) / divisor
        # On a great circle between equal latitudes, tan(latitude) is
        # proportional to cos(longitude - midpoint_longitude).
        value = tan(radians(lat))
        return self.latitudes[0] * scale <= value <= self.latitudes[1] * scale


def viewports(default):
    ring = [tuple(map(float, p.split())) for p in default.removeprefix('POLYGON((').removesuffix('))').split(',')]
    xs = sorted({x for x, _ in ring})
    south, north = sorted({y for _, y in ring})
    assert ring[0] == ring[-1] and len(xs) == 17 and set(ring) == {(x, y) for x in xs for y in (south, north)}
    return {'opening': Viewport(xs, south, north), 'puget_sound': Viewport([-123, -121.5], 47, 48.5),
            'los_angeles_pan': Viewport([-119, -117.5], 33.5, 35), 'seattle_zoom': Viewport([-122.45, -122.26], 47.55, 47.70),
            'empty_pacific': Viewport([-148, -147.5], 32, 33)}


def read_rows(endpoint, path, sheet, windows):
    full, keys, states = Counter(), Counter(), Counter()
    visible = {name: Counter() for name in windows} if sheet == 'Schools' else {}
    fields = FIELDS[sheet]
    with Connection(endpoint, path) as db:
        assert db.catalog.get_table_names('Extract') == [TABLE]
        schema = [(c.name.unescaped, str(c.type), str(c.nullability)) for c in db.catalog.get_table_definition(TABLE).columns]
        assert schema == [(k, 'TEXT', 'Nullability.NULLABLE') for k in fields] + [('Geometry', 'TABLEAU.TABGEOGRAPHY', 'Nullability.NULLABLE')]
        sql = f'SELECT * FROM {TABLE}'
        if visible:
            sql = f'SELECT *, CAST("Geometry" AS TEXT), CAST(CAST("Geometry" AS TEXT) AS TABLEAU.TABGEOGRAPHY) FROM {TABLE}'
        with db.execute_query(sql) as rows:
            for row in rows:
                names = tuple(row[:len(fields)])
                geo = row[len(fields)]
                assert all(isinstance(n, str) for n in names) and isinstance(geo, bytes) and geo
                exact = (*names, sha256(geo).hexdigest())
                full[exact] += 1
                if sheet == 'District':
                    keys[names[:2]] += 1
                    states[names[0]] += 1
                else:
                    keys[names] += 1
                    point, rebuilt_geo = row[-2:]
                    match = re.fullmatch(r'POINT\(([-.0-9]+) ([-.0-9]+)\)', point)
                    assert geo == rebuilt_geo and match, 'School point did not round-trip in its original bytes'
                    x, y = map(float, match.groups())
                    assert -180 <= x <= 180 and -90 <= y <= 90
                    for name, window in windows.items():
                        if window.contains(x, y):
                            visible[name][exact] += 1
    assert multiset_sha(full) == MULTISETS[sheet]
    summary = {'schema': schema, 'rows': full.total(), 'distinct_keys': len(keys), 'max_key_multiplicity': max(keys.values()),
               'distinct_full_rows': len(full), 'max_full_row_multiplicity': max(full.values()), 'full_multiset_sha256': MULTISETS[sheet],
               'null_fields': 0, 'districts_per_jurisdiction': dict(sorted(states.items()))}
    if sheet == 'District':
        assert (full.total(), len(keys), len(states), len(full)) == (13239, 13239, 54, 13239)
    else:
        assert (full.total(), len(keys), len(full), max(keys.values()), max(full.values())) == (100682, 88667, 100446, 70, 13)
        assert visible['seattle_zoom'] and visible['seattle_zoom'] < visible['puget_sound'] < visible['opening']
        assert visible['los_angeles_pan'] and visible['los_angeles_pan'] < visible['opening']
        assert not (visible['los_angeles_pan'] & visible['puget_sound']) and not visible['empty_pacific']
        summary['binary_coordinate_roundtrips'] = full.total()
    return full, visible, summary


def verify(package=None):
    package = Path(package) if package is not None else CASE / 'outputs/replicated-workbook.twbx'
    lock_file = CASE / 'inputs/source-lock.json'
    assert digest(lock_file) == '7d003eb0976682ce534a0e5dc87afe6dc28853007060268ac5b55784f99bc4d9'
    lock = json.loads(lock_file.read_bytes())
    assert lock['source_workbook_used_by_builder'] is False
    records = {r['file']: r for r in lock['extracted_data']}
    data, scenarios = {}, {}
    with ZipFile(package) as archive, TemporaryDirectory(dir=package.parent) as directory:
        assert len(archive.infolist()) == 3 and set(archive.namelist()) == {'replicated-workbook.twb', *FILES.values()} and archive.testzip() is None
        root = etree.fromstring(archive.read('replicated-workbook.twb'), etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=True))
        default, wiring = check_wiring(root)
        xsd = check_xsd(root)
        invalid_bindings = [
            ('target_worksheet_as_source', 'datagraph/graph/nodes/' + VIEWPORT + 'map-viewport-node', 'sheet-identifier', root.find('worksheets/worksheet[@name="Schools"]/simple-id').get('uuid')),
            ('node_id_as_input_pin', 'datagraph/graph/edges/edge', 'to', wiring['sink']['node-guid']),
            ('false_school_filter', 'worksheets/worksheet[@name="Schools"]/table/view/filter/groupfilter', 'member', 'false'),
        ]
        for label, path, attribute, value in invalid_bindings:
            invalid = deepcopy(root)
            invalid.find(path).set(attribute, value)
            try:
                check_wiring(invalid)
            except AssertionError:
                continue
            raise AssertionError(f'Wiring check accepted {label}')
        wiring['negative_controls_rejected'] = [item[0] for item in invalid_bindings]
        windows = viewports(default)
        ids = {}
        xml = etree.tostring(root, method='c14n', with_comments=False)
        normalized = GENERATED_ID.sub(lambda m: ids.setdefault(m[0], f'__ID_{len(ids)}__'.encode()), xml)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_dir': directory}) as engine:
            for sheet, filename in FILES.items():
                original = CASE / 'inputs' / filename
                record = records[f'inputs/{filename}']
                member = Path(directory) / filename
                with archive.open(filename) as source, member.open('xb') as target:
                    copyfileobj(source, target, length=1024 * 1024)
                assert original.stat().st_size == record['bytes'] and digest(original) == record['sha256']
                expected, expected_visible, stats = read_rows(engine.endpoint, original, sheet, windows)
                actual, actual_visible, actual_stats = read_rows(engine.endpoint, member, sheet, windows)
                assert expected == actual and actual_stats == stats and expected_visible == actual_visible
                data[sheet] = {**stats, 'filename': filename, 'bytes': record['bytes'], 'sha256': record['sha256'],
                               'packed_bytes': member.stat().st_size, 'packed_sha256': digest(member)}
                for name, selected in actual_visible.items():
                    sample = min(selected) if selected else None
                    scenarios[name] = {'rows': selected.total(), 'distinct_name_geometry': len(selected),
                                       'name_geometry_multiset_sha256': multiset_sha(selected), 'example_name_geometry': sample}
    return {'passed': ['locked-data', 'viewport-wiring', 'viewport-school-oracle'], 'sha256': digest(package), 'bytes': package.stat().st_size,
            'xml_normalized_generated_ids_sha256': sha256(normalized).hexdigest(), 'wiring': wiring, 'xsd': xsd, 'data': data,
            'expected_school_rows_by_viewport': scenarios, 'oracle_scope': 'Independent spherical polygon containment on the package and lock, including multiplicities. Client panning, auto-fit, reset and rendering pending.'}


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2, ensure_ascii=False))
