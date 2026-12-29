"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


W, H, DASH = 1000, 600, 'Monthly Sales'
NAME = 'Sales Extremes'


def model(hp, db, target):
    monthly = defaultdict(dict)
    query = '''SELECT EXTRACT(YEAR FROM "Order Date"), EXTRACT(MONTH FROM "Order Date"), "Category", "Sub-Category", SUM("Sales")
               FROM "Extract"."Extract" GROUP BY 1,2,3,4'''
    for year, month, cat, sub, amount in db.execute_list_query(query):
        monthly[str(year), cat, sub][int(month)] = amount
    cells = []
    for key, values in monthly.items():
        for i, title in enumerate('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), 1):
            cells.append((*key, f'{i:02} {title}', values.get(i), values.get(i, 0)))
        annual = sum(values.values())
        cells.append((*key, 'Grand Total', annual, annual))
    extract(hp, target, [('Year','s'), ('Category','s'), ('Sub-Category','s'), ('Month','s'),
                         ('Observed','n'), ('Sales','n')], cells)


def render(e):
    e.set_field_format('Sales', 'c$#,##0')
    e.add_calculated_field('Extreme', '''IF SUM([Observed]) = WINDOW_MAX(SUM([Observed])) THEN 'High'
        ELSEIF SUM([Observed]) = WINDOW_MIN(SUM([Observed])) THEN 'Low' ELSE 'Other' END''',
        datatype='string', role='measure', field_type='nominal', table_calc='Rows')
    e.add_calculated_field('Cell width','1')
    e.add_worksheet(NAME)
    e.configure_chart(NAME, mark_type='Bar', rows=['Sub-Category'], columns=['Month','MIN(Cell width)'],
        color='Extreme', color_map={'High':'#28789d','Low':'#bd3659','Other':'#ffffff'},
        label='SUM(Sales)', sort_descending='SUM(Sales)',
        table_calc_overrides={'Extreme':[{'ordering-type':'Field','ordering-field':'Sub-Category'}]}, filters=[
            dict(column='Year',values=['2017'],ui_domain='database'),
            dict(column='Category',values=['Furniture','Technology'],ui_domain='database')])
    e.configure_worksheet_style(NAME, hide_row_field_labels=True, hide_col_field_labels=True,
        hide_gridlines=True,hide_zeroline=True,hide_sort_controls=True,
        axis_style={'per_field':[dict(field='MIN(Cell width)',scope='cols',attr='display',value='false')],
                    'encodings':[dict(field='MIN(Cell width)',scope='cols',min=0,max=1,range_type='fixed',**{'class':'0'})]},
        header_formats=[dict(field='Sub-Category',attr='height',value='25'),dict(field='Sub-Category',attr='width',value='85')],
        pane_datalabel_style={'text-align':'center','vertical-align':'center','font-size':'9'},
        pane_mark_style={'size':'1.90','mark-labels-mode':'all','mark-labels-cull':'false','mark-labels-show':'true','has-stroke':'true','stroke-color':'#dddddd'})
    dashboard(e, [text('MAX and MIN Sales by Month',275,4,620,48,23,'#000000'),
        zone('filter',325,51,140,59,worksheet=NAME,field='Year',mode='dropdown',values='database'),
        zone('filter',480,51,211,59,worksheet=NAME,field='Category',mode='checkdropdown',values='database'),
        zone('worksheet',2,117,996,454,name=NAME,show_title=False,fit='width'),
        text('#WorkoutWednesday  |  @RodyZakovich',4,574,480,26,10)])


if __name__ == "__main__":
    build()
