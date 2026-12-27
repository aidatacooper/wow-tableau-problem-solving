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


def params(e, choices):
    for name, options in choices.items():
        e.add_parameter(name, datatype='string', default_value=options[0],
                        domain_type='list', allowed_values=options)


def dim(e, name, expr):
    e.add_calculated_field(name, expr, datatype='string', role='dimension')


def ctrl(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def sql(db, query):
    return db.execute_list_query(query.replace('@', '"Extract"."Extract"'))


def table(hp, target, fields, records):
    extract(hp, target, [v.rsplit(':', 1) for v in fields.split('|')], records)


def present(e, name, heading, caption, controls=(), top=92):
    dashboard(e, [text(heading, 18, 8, W-32, 42, 19),
                  text(caption, 20, 53, W-36, 32, 11, '#4a6378'),
                  *controls, sheet(name, 12, top, W-24, H-top-12)])

W,H,DASH=850,650,'East and West'
COLORS={'East':'#F3AF65','West':'#62A9A2'}

def model(hp,db,target):
    data=sql(db,'''select extract(month from "Order Date")::integer, "Region",
        sum("Order Quantity"),sum("Sales") from @
        where extract(year from "Order Date")=2015 and "Region" in ('East','West') group by 1,2''')
    table(hp,target,'Month:d|Region:s|Quantity:i|Sales:n|Period:s',
          [(date(2015,m,11 if r=='East' else 19),r,q,s,date(2015,m,1).strftime('%B')) for m,r,q,s in data])

def render(e):
    name='2015 monthly comparison'
    e.add_worksheet(name)
    e.set_field_format('Sales','c$#,##0')
    e.set_field_format('Month','*mmm')
    e.configure_layered_chart(name,columns=['EXACTDATE(Month)'],rows=['SUM(Quantity)','SUM(Sales)'],synchronized=False,
        panes=[dict(axis='SUM(Quantity)',mark_type='Bar',color='Region',color_map=COLORS,tooltip=['ATTR(Period)','SUM(Sales)','SUM(Quantity)'],mark_style={'size':'0.84'}),
               dict(axis='SUM(Sales)',mark_type='Line',color='Region',color_map=COLORS,tooltip=['ATTR(Period)','SUM(Sales)','SUM(Quantity)'],mark_style={'size':'1.1'})])
    for idx,f in enumerate(['Quantity','Sales']):
        e.configure_custom_tooltip(name,[dict(field='Region',bold=True),dict(text=' in '),dict(field='ATTR(Period)'),dict(text='\nSales: '),dict(field='SUM(Sales)'),dict(text='\nQuantity: '),dict(field='SUM(Quantity)')],pane_index=idx)
    e.configure_worksheet_style(name,label_formats=[dict(field='EXACTDATE(Month)',attr='text-format',value='*mmm')],axis_style=dict(per_field=[dict(field='EXACTDATE(Month)',scope='cols',attr='title',value='Month'),dict(field='SUM(Quantity)',scope='rows',attr='title',value='Order Quantity')]))
    present(e,name,'How do East and West compare in 2015?','Bars   Order quantity      /      Lines   Sales ($)             East   Orange        West   Teal')


if __name__ == '__main__':
    build()
