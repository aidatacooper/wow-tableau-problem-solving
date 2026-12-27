"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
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


def query(db, expression):
    return db.execute_list_query(expression.replace('@table', '"Extract"."Extract"'))


def parameter(e, name, values, default, kind='string'):
    e.add_parameter(name, datatype=kind, default_value=str(default), domain_type='list',
                    allowed_values=[str(v) for v in values])


def select(e, formula):
    e.add_calculated_field('Selection', 'IF ' + formula + ' THEN "Keep" ELSE "Skip" END',
                           datatype='string', role='dimension')
    return [dict(column='Selection', values=['Keep'])]


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 63, parameter=name, mode='compact')


def clean(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
        hide_gridlines=True, hide_zeroline=True, hide_table_dividers=True, **style)


def fix(x, y):
    return {'x': {'min': str(x[0]), 'max': str(x[1])}, 'y': {'min': str(y[0]), 'max': str(y[1])}}


def string(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


W,H,DASH=500,800,'Increasing customer sales'


def model(hp,db,target):
    annual=defaultdict(dict)
    for customer,y,sales in query(db,'SELECT "Customer Name",EXTRACT(YEAR FROM "Order Date"),SUM("Sales") FROM @table GROUP BY 1,2'):
        annual[customer][int(y)]=sales
    rows=[]
    for name,values in annual.items():
        if len(values)==4 and all(values[y]>values[y-1] for y in (2015,2016,2017)):
            for y,amount in values.items():
                rows.append((name,str(y),amount,values[2017] if y==2017 else 0.0))
    extract(hp,target,[('Customer Name','s'),('Year','s'),('Sales','n'),('Latest sales','n')],rows)


def render(e):
    e.set_field_format('Sales','c$#,##0')
    e.add_worksheet('Growth')
    e.configure_chart('Growth',mark_type='Text',rows=['Customer Name'],columns=['Year'],label='SUM(Sales)',
                      sort_descending='SUM(Latest sales)',sort_field='Customer Name')
    clean(e,'Growth',pane_cell_style={'text-align':'right','vertical-align':'center'},
          pane_datalabel_style={'font-size':'12'},
          header_formats=[dict(field='Customer Name',attr='width',value='141'),dict(field='Year',attr='font-size',value='12')])
    dashboard(e,[text('These Customers just',85,10,407,51,22,'#333333'),text('Go Up and Up',139,55,330,49,22,'#333333'),
        sheet('Growth',10,109,480,643),text('#WorkoutWednesday   /   Design by Rody Zakovich',97,756,400,36,10,'#5e5e5e')])


if __name__ == '__main__':
    build()
