import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, SchemaName, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
SOURCE = HERE / 'inputs/federated_17bqoej1p6snlw12b6m1a0.hyper'
SOURCE_SHA = '040e179e4f95ed5beeae627247a2b0eda90088885d60b77f36b44ea8e516e0e3'
DASHBOARD = '2026_05_13_WW19_Customer_Spend_Insights'
TITLE = 'Customer Spend Insights'

# The same entries supply the mark palette and the always-visible dashboard key.
CATEGORIES = {
    'High Purchase Outlier': ('#d54f54', 'Red', 'Either purchase is $10,000 or more.'),
    'Outlier': ('#805abe', 'Purple', 'Both exceed their cutoffs.'),
    'First Purchase Outlier': ('#df8e33', 'Orange', 'Only the first exceeds its cutoff.'),
    'Second Purchase Outlier': ('#377ca8', 'Blue', 'Only the second exceeds its cutoff.'),
    'Typical': ('#497d86', 'Teal', 'Neither purchase exceeds its cutoff.'),
}
DIRECTIONS = {
    '▶': (':filled/right-triangle', 'First purchase higher (includes ties)'),
    '▲': (':filled/triangle', 'Second purchase higher'),
}
FILTERS = {
    'Typical': 'Typical',
    'Outlier': 'Outlier',
    'First Purchase Outlier': 'First Purchase Outliers',
    'Second Purchase Outlier': 'Second Purchase Outliers',
    'High Purchase Outlier': 'High Purchase Outliers',
}

QUERY = '''WITH days AS (
    SELECT "Customer ID", MIN("Customer Name") AS "Customer", "Order Date", SUM("Sales") AS amount
    FROM @source GROUP BY "Customer ID","Order Date"), orders AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY "Customer ID" ORDER BY "Order Date") AS purchase FROM days), pairs AS (
    SELECT "Customer ID", MIN("Customer") AS "Customer", MAX(CASE WHEN purchase=1 THEN amount END) AS "First Purchase",
        MAX(CASE WHEN purchase=2 THEN amount END) AS "Second Purchase" FROM orders WHERE purchase<=2 GROUP BY 1), limits AS (
    SELECT *, AVG("First Purchase") OVER () AS "First Mean", AVG("Second Purchase") OVER () AS "Second Mean",
        AVG("First Purchase") OVER ()+3*STDDEV_SAMP("First Purchase") OVER () AS "First Threshold",
        AVG("Second Purchase") OVER ()+3*STDDEV_SAMP("Second Purchase") OVER () AS "Second Threshold" FROM pairs)
    , classified AS (SELECT *, ABS("First Purchase"-"Second Purchase") AS "Purchase Difference",
       CASE WHEN "First Purchase">=10000 OR "Second Purchase">=10000 THEN 'High Purchase Outlier'
            WHEN "First Purchase">"First Threshold" AND "Second Purchase">"Second Threshold" THEN 'Outlier'
            WHEN "First Purchase">"First Threshold" THEN 'First Purchase Outlier'
            WHEN "Second Purchase">"Second Threshold" THEN 'Second Purchase Outlier' ELSE 'Typical' END AS "Outlier Type",
       CASE WHEN "First Purchase">="Second Purchase" THEN '▶' ELSE '▲' END AS "Purchase Direction"
    FROM limits)
    SELECT *,NULL AS "Guide point",NULL AS "Guide maximum",NULL AS "Guide default maximum" FROM classified
    UNION ALL SELECT NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,guide,
       MAX(GREATEST("First Purchase","Second Purchase")),
       MAX(CASE WHEN "Outlier Type"<>'High Purchase Outlier' THEN GREATEST("First Purchase","Second Purchase") END)
    FROM classified CROSS JOIN (VALUES (0),(1)) AS endpoints(guide) WHERE "Second Purchase" IS NOT NULL GROUP BY guide'''


def run(text, size=12, *, color='#25343d', bold=False, font='Arial'):
    return dict(text=text, font_size=size, font_color=color, bold=bold, font_name=font)


def text_zone(height, *runs):
    return {'type': 'text', 'fixed_size': height, 'runs': list(runs)}


def dashboard_layout():
    guide = [
        text_zone(52, run(TITLE, 18, bold=True)),
        text_zone(54, run('Which was larger for each customer:\nthe first purchase or the second?')),
        text_zone(36, run('Purchase direction', 14, bold=True)),
    ]
    for symbol, (_, meaning) in DIRECTIONS.items():
        guide.append(text_zone(40, run(symbol, 15, font='Segoe UI Symbol'), run('  ' + meaning)))
    guide.extend([
        text_zone(58, run('The diagonal marks equal spending.\nLarger triangles show a larger dollar gap.', 11)),
        text_zone(36, run('Outlier category', 14, bold=True)),
        text_zone(56, run('Each cutoff is the purchase mean plus\nthree sample standard deviations.', 11)),
    ])
    for category, (color, color_name, rule) in CATEGORIES.items():
        guide.append(text_zone(60,
            run('■', 14, color=color, font='Segoe UI Symbol'), run('  ' + category, bold=True),
            run('\n' + color_name + ' · ' + rule, 11)))
    guide.append({'type': 'empty'})
    sidebar = {'type': 'container', 'direction': 'vertical', 'fixed_size': 396,
               'style': {'padding': '10'}, 'children': guide}
    plot = {'type': 'worksheet', 'name': 'Viz', 'fit': 'entire', 'show_title': False}
    controls = [{'type': 'paramctrl', 'parameter': name, 'mode': 'compact',
                 'weight': 1 if name in ('Typical', 'Outlier') else 1.5} for name in FILTERS.values()]
    return {'type': 'container', 'direction': 'vertical', 'style': {'background-color': '#faf8f3', 'padding': '12'},
            'children': [
                {'type': 'container', 'direction': 'horizontal', 'children': [sidebar, plot]},
                {'type': 'container', 'direction': 'horizontal', 'fixed_size': 64, 'children': controls},
            ]}


def configure(editor):
    for category, name in FILTERS.items():
        default = 'Hide' if category == 'High Purchase Outlier' else 'Show'
        editor.add_parameter(name, 'string', default, 'list', allowed_values=['Show', 'Hide'])
    cases = ' '.join(f'WHEN "{group}" THEN [{name}]="Show"' for group, name in FILTERS.items())
    include = f'NOT ISNULL([Guide point]) OR (NOT ISNULL([Second Purchase]) AND (CASE [Outlier Type] {cases} ELSE FALSE END))'
    editor.add_calculated_field('Include mark', include, datatype='boolean', role='dimension', field_type='nominal')
    for name, formula in {
        'Equal spend': 'IF [Guide point]=0 THEN 0 ELSEIF [Guide point]=1 THEN IIF([High Purchase Outliers]="Show",[Guide maximum],[Guide default maximum]) END',
        'First purchase USD': 'IFNULL([Equal spend],[First Purchase])',
        'Second purchase USD': '[Second Purchase]',
    }.items():
        editor.add_calculated_field(name, formula)
        editor.set_field_format(name, '$#,##0;($#,##0)')

    editor.add_worksheet('Viz')
    editor.configure_layered_chart('Viz', columns=['AVG(First purchase USD)'],
        rows=['AVG(Equal spend)', 'AVG(Second purchase USD)'], panes=[
            dict(axis='AVG(Equal spend)', mark_type='Line', path='Guide point', mark_style={'mark-color': '#637986'}),
            dict(axis='AVG(Second purchase USD)', mark_type='Shape', detail='Customer ID', shape='Purchase Direction',
                 shape_map={key: shape for key, (shape, _) in DIRECTIONS.items()}, size='SUM(Purchase Difference)',
                 color='Outlier Type', color_map={key: spec[0] for key, spec in CATEGORIES.items()},
                 tooltip=['Customer', 'SUM(First Purchase)', 'SUM(Second Purchase)', 'SUM(Purchase Difference)',
                          'Outlier Type', 'MIN(First Threshold)', 'MIN(Second Threshold)']),
        ], filters=[{'column': 'Include mark', 'values': [True]}])
    editor.configure_worksheet_style('Viz', axis_style={'per_field': [
        {'field': 'AVG(First purchase USD)', 'attr': 'title', 'value': 'First purchase (USD)', 'scope': 'cols'},
        {'field': 'AVG(Equal spend)', 'attr': 'title', 'value': 'Second purchase (USD)', 'scope': 'rows'},
        {'field': 'AVG(Second purchase USD)', 'attr': 'display', 'value': 'false', 'scope': 'rows'},
    ]})
    editor.set_worksheet_title('Viz', TITLE)
    editor.add_dashboard(DASHBOARD, 1200, 800, layout=dashboard_layout())
    editor.set_active_dashboard(DASHBOARD)


def build():
    if (HERE / 'evidence/batch-ready.json').exists():
        raise RuntimeError('案例工作簿已冻结')
    with SOURCE.open('rb') as handle:
        if hashlib.file_digest(handle, 'sha256').hexdigest() != SOURCE_SHA:
            raise ValueError('锁定的 Hyper 输入指纹不符')
    OUTPUT.parent.mkdir(exist_ok=True)
    editor = TWBEditor('')
    with TemporaryDirectory(dir=OUTPUT.parent) as temp:
        data = Path(temp) / 'case-data.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
            with Connection(process.endpoint, str(data), CreateMode.CREATE) as db:
                db.catalog.create_schema('Extract')
                db.catalog.attach_database(SOURCE, 'source')
                source, = db.catalog.get_table_names(SchemaName('source', 'Extract'))
                db.execute_command('CREATE TABLE "case-data"."Extract"."Extract" AS ' + QUERY.replace('@source', str(source)))
        editor.set_hyper_connection(str(data))
        configure(editor)
        candidate = Path(temp) / OUTPUT.name
        editor.save(candidate)
        candidate.replace(OUTPUT)
    return OUTPUT


if __name__ == '__main__':
    print(build())
