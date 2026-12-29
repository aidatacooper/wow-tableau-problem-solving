"""回读五个图层、路径依赖及由锁定数据派生的两张逻辑表。"""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cwtwb
from cwtwb.validator import load_workbook_root, validate_against_schema

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_replication import Connection, PACKAGE, SHEET, VIEW, hyper_process, inputs


def verify():
    if not __debug__:
        raise RuntimeError("Assertions are required")
    root = load_workbook_root(PACKAGE)
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.errors
    assert root.xpath('./dashboards/dashboard/@name') == [VIEW]
    table, = root.xpath('./worksheets/worksheet[@name=$sheet]/table', sheet=SHEET)
    layers = table.xpath('./panes[@customization-axis="layer"]/pane[@generated-title]')
    assert [layer.find('mark').get('class') for layer in layers] == ['Text', 'Line', 'Circle', 'Circle', 'Circle']
    captions = [
        ['Prefecture:', 'Self-sufficiency ratio for food in calorie base 【%】:'],
        ['Prefecture:', 'Path Percent Point:', 'Colour - Spiral:'],
        [], ['Colour - Spiral:'], [],
    ]
    for layer, expected_captions in zip(layers, captions, strict=True):
        assert layer.get('inert') == 'true'
        assert layer.get('selection-relaxation-option') == 'selection-relaxation-disallow'
        tooltip, = layer.xpath('./customized-tooltip[@show-buttons="false"]')
        runs = tooltip.xpath('./formatted-text/run')
        assert [run.text.rstrip() for run in runs if run.get('fontcolor')] == expected_captions
        assert sum(bool(run.text and run.text.startswith('<')) for run in runs) == len(expected_captions)
        if not expected_captions:
            assert all(not run.text for run in runs)
        geometry, = layer.xpath('./encodings/geometry/@column')
        assert geometry in layer.xpath('./encodings/lod/@column')
    assert [layer.xpath('.//format[@attr="size"]/@value') for layer in layers[2:]] == [['0.38'], ['0.55'], ['0.29']]
    path, = layers[1].xpath('./encodings/path/@column')
    deps, = table.xpath('./view/datasource-dependencies')
    field, = root.xpath('./datasources/datasource/column[@caption="Path Percent"]/@name')
    instance, = deps.xpath('./column-instance[@column=$field]/@name', field=field)
    assert path == f'[{deps.get("datasource")}].{instance}'
    # A field present only in the tooltip does not bind the line path.
    assert len(table.xpath('./panes/pane/encodings/path')) == 1
    assert layers[1].get('generated-title') == 'Spiral'
    path_source, = root.xpath('./datasources/datasource/column[@name=$field]', field=field)
    assert (path_source.get('datatype'), path_source.get('role'), path_source.get('type')) == (
        'integer', 'dimension', 'ordinal')
    assert path_source.find('calculation').get('formula') == '[Percent Point]'
    path_pill, = deps.xpath('./column-instance[@column=$field]', field=field)
    assert (path_pill.get('derivation'), path_pill.get('type')) == ('None', 'ordinal')
    assert instance == f'[none:{field[1:-1]}:ok]'
    assert f'<{path}>' in layers[1].xpath('customized-tooltip/formatted-text/run/text()')
    assert any(ref.endswith('.[none:Prefecture:nk]') for ref in layers[1].xpath('encodings/lod/@column'))
    relation, = root.xpath('.//object-graph/relationships/relationship/expression')
    assert relation.get('op') == '='
    assert [node.get('op') for node in relation] == ['[Rates Key]', '[Scaffold Key]']

    with TemporaryDirectory(dir=Path(__file__).resolve().parent / "outputs") as folder, ZipFile(PACKAGE) as archive:
        stage = Path(folder)
        member, = (name for name in archive.namelist() if name.endswith('.hyper'))
        related = stage / 'candidate.hyper'
        related.write_bytes(archive.read(member))
        with hyper_process(stage) as engine, Connection(engine.endpoint, inputs()[0]) as original, Connection(engine.endpoint, related) as packed:
            names = original.catalog.get_table_names('Extract')
            rates, = (table for table in names if table.name.unescaped.startswith('Food '))
            steps, = (table for table in names if table.name.unescaped.startswith('Circle '))
            expected_rates = original.execute_list_query(f'SELECT * FROM {rates} ORDER BY 3 DESC, 2')
            expected_steps = original.execute_list_query(f'SELECT * FROM {steps} ORDER BY 1')
            actual_rates = packed.execute_list_query('SELECT * FROM "Extract"."Prefecture Rates" ORDER BY "Ratio" DESC, "Prefecture"')
            actual_steps = packed.execute_list_query('SELECT * FROM "Extract"."Circle Scaffold" ORDER BY "Percent Point"')
            assert len(expected_rates) == 47 and len(expected_steps) == 301
            assert actual_steps == [[point, 1] for point, in expected_steps]
            for index, (original_row, packed_row) in enumerate(zip(expected_rates, actual_rates, strict=True)):
                year, region, ratio = original_row
                assert packed_row == [str(year), region, ratio, 5 * (index % 10) - 22.5, 10 - 5 * (index // 10), 1]
            valid = packed.execute_scalar_query('SELECT COUNT(*) FROM "Extract"."Prefecture Rates" p '
                    'JOIN "Extract"."Circle Scaffold" s ON p."Rates Key" = s."Scaffold Key" '
                    'WHERE s."Percent Point" <= p."Ratio"')
            assert valid == sum(ratio + 1 for _, _, ratio in expected_rates) == 2539
    return dict(acceptance={'locked-data': 'passed'},
                sha256=sha256(PACKAGE.read_bytes()).hexdigest(), sdk_version=cwtwb.__version__,
                sdk_import_path=cwtwb.__file__, tableau_xsd='passed', native_layer_count=len(layers),
                path_binding_verified=True, prefectures=len(actual_rates), scaffold_rows=len(actual_steps),
                valid_percent_points=valid, desktop_open=None, browser_actions_tested=False)


if __name__ == '__main__':
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
