from hashlib import file_digest
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASHBOARD = '2025_10_01_WW40_Scatter_Zoom_Reset'
SCATTER, RESET = 'Scatter', 'Reset'
PARAMETERS = {'X Min': '[Parameter 1]', 'X Max': '[Parameter 2]', 'Y Min': '[Parameter 3]', 'Y Max': '[Parameter 4]'}
COLORS = {'Lower sales / profit': '#cc719d', 'Lower sales / loss': '#3459a7',
          'Higher sales / profit': '#067449', 'Higher sales / loss': '#b76d20'}
X, Y, Y_BOUND = 'AVG(Sales USD)', 'AVG(Profit USD)', 'AVG(Profit Bounds)'
MONEY = '$#,##0.####;($#,##0.####)'


def customer_extract(target):
    lock = json.loads((HERE / 'inputs/source-lock.json').read_bytes())
    item, = lock['extracted_data']
    source = HERE / item['file']
    with source.open('rb') as stream:
        assert file_digest(stream, 'sha256').hexdigest() == item['sha256'] and source.stat().st_size == item['bytes']
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
        with Connection(hp.endpoint, target, CreateMode.CREATE) as db:
            db.catalog.create_schema('Extract')
            db.catalog.attach_database(source, 'orders')
            db.execute_command('''CREATE TABLE "customers"."Extract"."Extract" AS
                SELECT "Customer Name" AS "Customer", SUM(CAST("Sales" AS NUMERIC(18,4)))::NUMERIC(18,4) AS "Sales",
                       SUM(CAST("Profit" AS NUMERIC(18,4)))::NUMERIC(18,4) AS "Profit", 0 AS "Axis Bound"
                FROM "orders"."Extract"."Extract" GROUP BY 1
                UNION ALL SELECT NULL, NULL, NULL, -1 UNION ALL SELECT NULL, NULL, NULL, 1''')
            limits, = db.execute_list_query('''SELECT MIN("Sales")-2000, MAX("Sales")+2000,
                MIN("Profit")-2000, MAX("Profit")+2000 FROM "customers"."Extract"."Extract" WHERE "Axis Bound"=0''')
    return dict(zip(PARAMETERS, limits, strict=True))


def dimension(editor, name, formula, datatype='string'):
    editor.add_calculated_field(name, formula, datatype=datatype, role='dimension', field_type='nominal')


def define_fields(editor, limits):
    for key, internal in PARAMETERS.items():
        editor.add_parameter(key, 'real', str(limits[key]), 'any', internal_name=internal)
        editor.add_calculated_field('Reset ' + key, str(limits[key]))
    p = {k: '[Parameters].' + name for k, name in PARAMETERS.items()}
    editor.add_calculated_field('Sales USD', f'IF [Axis Bound]=-1 THEN {p["X Min"]} ELSEIF [Axis Bound]=1 THEN {p["X Max"]} ELSE [Sales] END')
    editor.add_calculated_field('Profit USD', 'IF [Axis Bound]=0 THEN [Profit] END')
    editor.add_calculated_field('Profit Bounds', f'IF [Axis Bound]=-1 THEN {p["Y Min"]} ELSEIF [Axis Bound]=1 THEN {p["Y Max"]} END')
    editor.add_calculated_field('Sales Reference', f'IF {p["X Min"]}<=5000 AND {p["X Max"]}>=5000 THEN 5000 END')
    editor.add_calculated_field('Profit Reference', f'IF {p["Y Min"]}<=0 AND {p["Y Max"]}>=0 THEN 0 END')
    # Fixed-point comparisons retain a selected mark at either edge after conversion to a real parameter.
    tests = []
    for key in PARAMETERS:
        metric = 'Sales' if key.startswith('X') else 'Profit'
        op = '>=' if key.endswith('Min') else '<='
        tests.append(f'ROUND([{metric}]*10000,0){op}ROUND({p[key]}*10000,0)')
    dimension(editor, 'In Window', '[Axis Bound]<>0 OR (' + ' AND '.join(tests) + ')', 'boolean')
    dimension(editor, 'Quadrant', "IF [Sales]>=5000 AND [Profit]>=0 THEN 'Higher sales / profit' ELSEIF [Sales]>=5000 THEN 'Higher sales / loss' ELSEIF [Profit]>=0 THEN 'Lower sales / profit' ELSE 'Lower sales / loss' END")
    dimension(editor, 'Reset Label', "'Reset Axis'")
    for field in ('Sales', 'Profit', 'Sales USD', 'Profit USD', 'Profit Bounds'):
        editor.set_field_format(field, MONEY)


def scatter(editor, sheet, limits):
    editor.add_worksheet(sheet)
    editor.configure_layered_chart(sheet, columns=[X], rows=[Y, Y_BOUND], synchronized=True,
        panes=[{'axis': Y, 'mark_type': 'Circle', 'color': 'Quadrant', 'detail': 'Customer',
                'tooltip': ['SUM(Sales)', 'SUM(Profit)'], 'color_map': COLORS,
                'mark_style': {'has-stroke': 'true', 'mark-transparency': '205'}},
               {'axis': Y_BOUND, 'mark_type': 'Circle', 'detail': 'Axis Bound',
                'mark_style': {'has-stroke': 'false', 'mark-transparency': '0'}}],
        filters=[{'column': 'In Window', 'values': [True]}])
    encodings = []
    for field, scope, key in ((X, 'cols', 'X'), (Y, 'rows', 'Y'), (Y_BOUND, 'rows', 'Y')):
        axis = {'field': field, 'scope': scope, 'class': '0', 'domain_expand': False}
        if field == Y_BOUND:
            axis.update(fold=True, synchronized=True)
        else:
            axis.update(range_type='fixed', min=str(limits[key+' Min']), max=str(limits[key+' Max']),
                        min_parameter=key+' Min', max_parameter=key+' Max')
        encodings.append(axis)
    editor.configure_worksheet_style(sheet, axis_style={'encodings': encodings, 'per_field': [
        {'field': X, 'scope': 'cols', 'attr': 'title', 'value': 'Sales (USD)'},
        {'field': Y, 'scope': 'rows', 'attr': 'title', 'value': 'Profit (USD)'},
        {'field': Y_BOUND, 'scope': 'rows', 'attr': 'display', 'value': 'false'}]})
    for field, reference, label in ((X, 'AVG(Sales Reference)', '$5,000 sales'), (Y, 'AVG(Profit Reference)', '$0 profit')):
        editor.add_reference_line(sheet, axis_field=field, value_field=reference, formula='average', label_type='custom', label=label, pane_index=0)
    editor.configure_custom_tooltip(sheet, [{'field': 'Customer', 'bold': True}, {'text': '\nSales  '}, {'field': 'SUM(Sales)'},
                                         {'text': '\nProfit  '}, {'field': 'SUM(Profit)'}, {'text': '\n'}, {'field': 'Quadrant'}], pane_index=0)


def make_dashboard(editor):
    editor.add_worksheet(RESET)
    editor.configure_chart(RESET, mark_type='Text', label='Reset Label', tooltip=[f'MIN(Reset {key})' for key in PARAMETERS])
    editor.configure_custom_label(RESET, [{'field': 'Reset Label', 'fontsize': 16, 'fontcolor': '#ffffff', 'bold': True}])
    editor.configure_worksheet_style(RESET, background_color='#161616', hide_borders=True, hide_gridlines=True,
                                     pane_cell_style={'text-align': 'center', 'vertical-align': 'center'},
                                     pane_datalabel_style={'color': '#ffffff', 'font-weight': 'bold', 'font-size': '16'})
    title = {'type': 'text', 'absolute': {'x': 1200, 'y': 1800, 'w': 77500, 'h': 6500},
             'runs': [{'text': 'Customer sales and profit | Select marks to zoom', 'font_size': 18, 'font_alignment': 0}]}
    reset = {'type': 'worksheet', 'name': RESET, 'absolute': {'x': 81400, 'y': 1800, 'w': 17400, 'h': 6500},
             'show_title': False, 'fit': 'entire', 'style': {'background-color': '#161616', 'padding': 0}}
    scatter_zone = {'type': 'worksheet', 'name': SCATTER, 'absolute': {'x': 800, 'y': 9750, 'w': 98400, 'h': 89000},
                    'show_title': False, 'fit': 'entire'}
    editor.add_dashboard(DASHBOARD, 1000, 800, layout={'type': 'container', 'direction': 'floating', 'children': [title, reset, scatter_zone]})
    for key in PARAMETERS:
        metric = 'Sales' if key.startswith('X') else 'Profit'
        editor.add_dashboard_action(DASHBOARD, 'parameter', source_sheet=SCATTER, source_field=f'SUM({metric})', target_parameter=key,
                                    aggregation='min' if key.endswith('Min') else 'max', caption=f'{SCATTER} {key}')
        editor.add_dashboard_action(DASHBOARD, 'parameter', source_sheet=RESET, source_field=f'MIN(Reset {key})', target_parameter=key, caption='Reset '+key)
    editor.set_active_dashboard(DASHBOARD)


def build():
    if (HERE / 'evidence/batch-ready.json').exists():
        raise RuntimeError('候选包已冻结')
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUTPUT.parent) as folder:
        target = Path(folder) / 'customers.hyper'
        limits = customer_extract(target)
        editor = TWBEditor('')
        # The integer sentinel is a discrete pane key. As a SUM it would
        # collapse the -1 / 0 / +1 boundary records into one helper mark.
        editor.set_hyper_connection(str(target), field_overrides={
            'Axis Bound': {'role': 'dimension', 'field_type': 'nominal'},
        })
        define_fields(editor, limits)
        scatter(editor, SCATTER, limits)
        make_dashboard(editor)
        temporary = Path(folder) / OUTPUT.name
        editor.save(temporary, validate=False)
        temporary.replace(OUTPUT)
    return OUTPUT


if __name__ == '__main__':
    print(build())
