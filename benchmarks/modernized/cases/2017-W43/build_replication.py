"""Build the rolling count dashboard from the locked transaction extract."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs' / 'replicated-workbook.twbx'
W, H, DASH = 1020, 720, 'Rolling count of items'
FOCUS = 'Binders and Binder Accessories'


def weekly(source, target):
    """Preserve gaps in elapsed weeks. Do not pad them with artificial marks."""
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp, \
            Connection(hp.endpoint, target, CreateMode.CREATE_AND_REPLACE) as db:
        db.catalog.attach_database(source, 'raw')
        db.execute_command('CREATE SCHEMA "model"."Extract"')
        db.execute_command('''
            CREATE TABLE "model"."Extract"."Extract" AS
            WITH sales AS (
                SELECT "Product Sub-Category" AS "Line",
                       DATE_TRUNC('week', "Order Date")::date AS monday,
                       COUNT("Product Name") AS "Items"
                FROM "raw"."Extract"."Extract"
                GROUP BY 1, 2
            )
            SELECT "Line", CAST((monday - MIN(monday) OVER (PARTITION BY "Line")) / 7 AS bigint) AS "Weeks",
                   "Items"
            FROM sales
            ORDER BY 1, 2''')
        return [row[0] for row in db.execute_list_query(
            'SELECT DISTINCT "Line" FROM "model"."Extract"."Extract" ORDER BY 1')]


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        lines = weekly(path, target)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(target))
        render(editor, lines)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def ctrl(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def render(e, lines):
    # Keep parameter names and values stable for existing dashboards and REST filters.
    windows = [f'{n}-Week Rolling Count of Items Sold' for n in range(8, 53)]
    e.add_parameter('Product', datatype='string', default_value=FOCUS, domain_type='list',
                    allowed_values=[FOCUS] + [line for line in lines if line != FOCUS])
    e.add_parameter('Window', datatype='string', default_value=windows[13 - 8],
                    domain_type='list', allowed_values=windows)
    e.add_calculated_field('Weeks since first sale', '[Weeks]', datatype='integer',
                           role='dimension', field_type='quantitative')
    e.add_calculated_field('Heading', "[Parameters].[Window]+' for '+[Parameters].[Product]",
                           datatype='string', role='dimension')
    e.add_calculated_field('Span', "SPLIT([Parameters].[Window],'-',1)",
                           datatype='string', role='dimension')
    # Table across traverses the weeks in each product line, including the current mark.
    e.add_calculated_field('Count in window',
                           "WINDOW_SUM(SUM([Items]), 1 - INT(SPLIT([Parameters].[Window], '-', 1)), 0)",
                           datatype='integer', table_calc='Rows')
    e.add_calculated_field('Highlighted',
                           'IF ATTR([Line]) = [Parameters].[Product] THEN [Count in window] END',
                           datatype='integer', table_calc='Rows')
    e.add_worksheet('Headline')
    e.configure_chart('Headline', mark_type='Text', label='Heading')
    e.configure_worksheet_style('Headline', pane_cell_style={'font-size': '16'}, disable_tooltip=True)
    name = 'Order lines'
    e.add_worksheet(name)
    grey, blue = 'Count in window', 'Highlighted'
    e.configure_layered_chart(
        name, columns=['Weeks since first sale'], rows=[grey, blue], axis_shelf='rows',
        panes=[
            dict(axis=grey, mark_type='Line', detail='Line', tooltip=['Span', 'SUM(Items)'],
                 mark_style={'size': '0.22', 'mark-color': '#D3D3D3'}),
            dict(axis=blue, mark_type='Line', detail='Line', tooltip=['Span', 'SUM(Items)'],
                 mark_style={'size': '1.1', 'mark-color': '#4E79A7'}),
        ])
    for index, field in enumerate([grey, blue]):
        e.configure_custom_tooltip(name, [
            dict(text='In week '), dict(field='Weeks since first sale'),
            dict(text=', Superstore sold '), dict(field='SUM(Items)', bold=True),
            dict(text=' units of '), dict(field='Line'), dict(text='. This is a '),
            dict(field='ATTR(Span)'), dict(text='-week rolling count of '),
            dict(field=field, bold=True), dict(text=' items sold.'),
        ], pane_index=index)
    e.configure_worksheet_style(name, axis_style=dict(
        encodings=[dict(field=blue, scope='rows', synchronized='true', fold='true', **{'class': '0'})],
        per_field=[dict(field=blue, scope='rows', attr='display', value='false'),
                   dict(field=grey, scope='rows', attr='title', title_parameter='Window')]))
    zones = [sheet('Headline', 14, 5, 980, 50), ctrl('Product', 248, 61, 350),
             ctrl('Window', 620, 61, 350), sheet(name, 12, 134, 994, 565)]
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


if __name__ == '__main__':
    build()
