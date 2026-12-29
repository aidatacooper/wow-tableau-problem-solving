"""从锁定提取数据及本地 cwtwb 生成五层地图候选。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from case_support import CASE, PACKAGE, Connection, CreateMode, Inserter, SqlType, TableDefinition, TableName
from case_support import TWBEditor, calc, dashboard, hyper_process, inputs, sheet
from tempfile import TemporaryDirectory

VIEW = '2025_11_04_WW45_Satellite_Chart'
SHEET = 'Trellis Spiral'


def prepare(stage):
    target = stage / 'related-scaffold.hyper'
    with hyper_process(stage) as engine:
        with Connection(engine.endpoint, inputs()[0]) as source:
            tables = source.catalog.get_table_names('Extract')
            rates, = (table for table in tables if table.name.unescaped.startswith('Food '))
            steps, = (table for table in tables if table.name.unescaped.startswith('Circle '))
            ratios = source.execute_list_query(f'SELECT * FROM {rates} ORDER BY 3 DESC NULLS LAST, 2')
            scaffold = source.execute_list_query(f'SELECT * FROM {steps} ORDER BY 1')
        assert len(ratios) == 47 and scaffold == [[point] for point in range(301)]
        with Connection(engine.endpoint, target, CreateMode.CREATE) as dest:
            dest.catalog.create_schema('Extract')
            definitions = (
                ('Prefecture Rates', ('Fiscal Year', 'Prefecture', 'Ratio', 'Center X', 'Center Y', 'Rates Key'),
                 (SqlType.text(), SqlType.text(), SqlType.int(), SqlType.double(), SqlType.double(), SqlType.int()),
                 [(str(year), name, ratio, 5 * (index % 10) - 22.5, 10 - 5 * (index // 10), 1)
                  for index, (year, name, ratio) in enumerate(ratios)]),
                ('Circle Scaffold', ('Percent Point', 'Scaffold Key'), (SqlType.int(), SqlType.int()),
                 [(point, 1) for point, in scaffold]),
            )
            for name, columns, types, rows in definitions:
                table = TableDefinition(TableName('Extract', name),
                                        [TableDefinition.Column(col, kind) for col, kind in zip(columns, types, strict=True)])
                dest.catalog.create_table(table)
                with Inserter(dest, table) as insert:
                    insert.add_rows(rows)
                    insert.execute()
    return target


def build(stage):
    editor = TWBEditor('')
    editor.set_hyper_connection(str(prepare(stage)), tables=[{'name': name} for name in ('Prefecture Rates', 'Circle Scaffold')],
                                relationships=[{'left': 'Prefecture Rates', 'right': 'Circle Scaffold',
                                                'keys': [['Rates Key', 'Scaffold Key']]}])
    editor.add_calculated_field('Path Percent', '[Percent Point]', datatype='integer', role='dimension', field_type='ordinal')
    calc(editor, 'Angle', '2 * PI() * [Percent Point] / 100')
    calc(editor, 'Radius', '(500 + [Percent Point]) / 450')
    calc(editor, 'Spiral Point', 'IF [Percent Point] <= [Ratio] AND [Ratio] > 0 THEN '
         'MAKEPOINT([Center Y] + COS([Angle]) * [Radius], [Center X] + SIN([Angle]) * [Radius]) END', 'spatial')
    calc(editor, 'Start Point', 'IF [Ratio] > 0 THEN MAKEPOINT([Center Y] + 500.0/450, [Center X]) END', 'spatial')
    calc(editor, 'End Point', 'MAKEPOINT([Center Y] + COS(2 * PI() * [Ratio] / 100) * (500 + [Ratio]) / 450, '
         '[Center X] + SIN(2 * PI() * [Ratio] / 100) * (500 + [Ratio]) / 450)', 'spatial')
    calc(editor, 'Center Point', 'MAKEPOINT([Center Y], [Center X])', 'spatial')
    calc(editor, 'Prefecture Label', '[Prefecture] + CHAR(10) + STR([Ratio]) + "%"', 'string')
    calc(editor, 'Ratio Band', 'IF [Percent Point] < 100 THEN "Under 100%" '
         'ELSEIF [Percent Point] < 200 THEN "100–199%" ELSE "200% and over" END', 'string')

    outline = '#343434'
    palette = {'Under 100%': '#f1b626', '100–199%': '#238cca', '200% and over': '#ec4770'}
    common = dict(inert=True, detail='Prefecture')
    layers = [
        dict(name='Prefecture and ratio', mark_type='Text', geometry='Center Point', label='Prefecture Label', **common),
        dict(name='Spiral', mark_type='Line', geometry='Spiral Point', path='Path Percent',
             color='Ratio Band', color_map=palette, **common),
        dict(name='Start', mark_type='Circle', geometry='Start Point', mark_color=outline, mark_size_value=0.38, **common),
        dict(name='End outline', mark_type='Circle', geometry='End Point', mark_color=outline, mark_size_value=0.55, **common),
        dict(name='End interior', mark_type='Circle', geometry='End Point', mark_color='#ffffff', mark_size_value=0.29, **common),
    ]
    for layer in layers:
        layer['map_fields'] = [layer['geometry']]
    editor.add_worksheet(SHEET)
    editor.configure_chart(SHEET, mark_type='Map', geographic_field='Center Point', map_layer_mode='native', map_layers=layers)
    editor.set_worksheet_selection_relaxation(SHEET, enabled=False)
    calc(editor, 'Spiral colour group', 'FLOOR([Path Percent] / 100)', 'integer')
    calc(editor, 'Endpoint colour group', 'FLOOR([Ratio] / 100)', 'integer')
    tooltips = [
        [('Prefecture:', 'Prefecture'), ('Self-sufficiency ratio for food in calorie base 【%】:', 'MIN(Ratio)')],
        [('Prefecture:', 'Prefecture'), ('Path Percent Point:', 'Path Percent'), ('Colour - Spiral:', 'MIN(Spiral colour group)')],
        [],
        [('Colour - Spiral:', 'MIN(Endpoint colour group)')],
        [],
    ]
    # The native map has an anchor pane before the five named layers.
    for pane_index, fields in enumerate(tooltips, 1):
        runs = []
        for caption, field in fields:
            if runs:
                runs.append({'text': '\n'})
            runs.extend([{'text': caption + '\t', 'fontcolor': '#757575'}, {'field': field, 'bold': True}])
        editor.configure_custom_tooltip(SHEET, runs or [{'text': ''}], pane_index=pane_index, show_buttons=False)
    editor.configure_worksheet_style(SHEET, hide_gridlines=True, hide_zeroline=True,
                                     map_style={'map_style': 'light', 'washout': 1.0})
    dashboard(editor, VIEW, 1000, 650, 'Japan | food self-sufficiency by prefecture, FY2019', sheet(SHEET, show_title=False))
    PACKAGE.parent.mkdir(exist_ok=True)
    editor.save(PACKAGE)


if __name__ == '__main__':
    if (CASE / 'evidence/batch-ready.json').exists():
        raise RuntimeError('案例工作簿已冻结')
    with TemporaryDirectory(prefix='wow-w44-map-') as folder:
        build(Path(folder))
