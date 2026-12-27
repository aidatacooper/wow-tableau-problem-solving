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


from math import sin, cos, tau
W,H,DASH=500,600,'Keep an eye on sales'
COLORS={'Corporate':'#f14b60','Consumer':'#68bda3','Home Office':'#20999f'}


def model(hp,db,target):
    weekly=defaultdict(lambda:defaultdict(float))
    for d,segment,amount in query(db,"""SELECT "Order Date","Segment","Sales" FROM @table
        WHERE "Table Name"='Orders' AND EXTRACT(YEAR FROM "Order Date")=2017"""):
        wk=1+(date(d.year,d.month,d.day)-date(2017,1,1)).days//7
        weekly[wk][segment]+=amount
    rows=[]
    for wk,values in sorted(weekly.items()):
        angle=tau*(wk-1)/max(weekly)
        radius=1.
        for segment in COLORS:
            share=values[segment]/sum(values.values())
            for edge,t in enumerate([radius,radius+share]):
                rows.append((f'Week {wk:02}',segment,str(edge),t*sin(angle),t*cos(angle),share,values[segment],t))
            radius+=share+.15
    extract(hp,target,[('Week','s'),('Segment','s'),('End','s'),('East','n'),('North','n'),('Share','n'),('Sales','n'),('Radius','n')],rows)


def render(e):
    e.set_field_format('Share','p0.0%')
    e.set_field_format('Sales','c$#,##0.00')
    e.add_worksheet('Spokes')
    e.configure_layered_chart('Spokes',columns=['MIN(East)'],rows=['MIN(North)'],
        panes=[dict(axis='MIN(North)',mark_type='Line',path='End',detail='Week',color='Segment',color_map=COLORS,
            tooltip=['MIN(Share)','MIN(Sales)','MIN(Radius)'],mark_style={'size':'1.38','line-interpolation':'linear'})])
    clean(e,'Spokes',hide_axes=True,background_color='#eae3d0',axis_style={'encodings':[
        dict(field='MIN(East)',scope='cols',range_type='fixed',min=-2.42,max=2.42),
        dict(field='MIN(North)',scope='rows',range_type='fixed',min=-2.42,max=2.42)]})
    e.configure_custom_tooltip('Spokes',[dict(field='Week',bold=True),dict(text='  •  '),dict(field='Segment'),
        dict(text='\nSales    '),dict(field='MIN(Sales)'),dict(text='  /  '),dict(field='MIN(Share)',bold=True),
        dict(text='\nRadius    '),dict(field='MIN(Radius)')])
    dashboard(e,[text('KEEP AN EYE ON SALES',99,3,360,32,16),text('Weekly Sales by Segment for 2017',67,37,430,38,13,'#666666'),
        sheet('Spokes',13,86,474,474),*[text('● '+k,43+142*i,560,145,31,10,c) for i,(k,c) in enumerate(COLORS.items())]])


if __name__ == '__main__':
    build()
