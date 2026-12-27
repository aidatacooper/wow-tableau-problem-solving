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


W,H,DASH=700,500,'Single sheet date drill down'


def model(hp,db,target):
    periods=defaultdict(list)
    for d,amount in query(db,"""SELECT "Order Date",SUM("Sales") FROM @table WHERE "Table Name"='Orders' GROUP BY 1"""):
        dt=date(d.year,d.month,d.day)
        y,m,day=dt.strftime('%Y'),dt.strftime('%Y-%m'),dt.isoformat()
        for parent,label,next_key in [('All',y,y),(y,m,m),(m,day,'All')]:
            periods[parent,label,next_key].append((dt,amount))
    rows=[]
    for (parent,label,next_key),orders in periods.items():
        dates=[d for d,s in orders]
        rows.append((parent,label,next_key,'Value',min(dates),max(dates),sum(v for d,v in orders)))
    # A bridge member under each parent allows multi-selection across years or months.
    for parent in sorted({p for p,k,n in periods}):
        rows.append((parent,None,parent,'Key',None,None,None))
    extract(hp,target,[('Parent','s'),('Period','s'),('Next','s'),('Role','s'),('First order','d'),('Last order','d'),('Sales','n')],rows)


def render(e):
    e.add_set('Drill keys','Next',members=['All'])
    e.add_calculated_field('Match','{ FIXED [Parent] : MAX(IF [Role]="Key" AND [Drill keys] THEN 1 ELSE 0 END) }')
    e.add_calculated_field('Any selection','{ FIXED : MAX(IF [Drill keys] THEN 1 ELSE 0 END) }')
    keep=select(e,'[Role]="Value" AND ([Match]=1 OR ([Any selection]=0 AND [Parent]="All"))')
    e.set_field_format('Sales','c$#,##0.00')
    for field in ('First order','Last order'):
        e.set_field_format(field,'*m/d/yyyy')
    for field,op,source in [('Begin','MIN','First order'),('Finish','MAX','Last order')]:
        e.add_calculated_field(field,'{ EXCLUDE [Period],[Next] : '+op+'(['+source+']) }',datatype='date',role='dimension',field_type='quantitative')
        e.set_field_format(field,'*m/d/yyyy')
    e.add_worksheet('Drill')
    e.configure_chart('Drill',mark_type='Bar',columns=['Period'],rows=['SUM(Sales)'],detail='Next',
        filters=keep,label='SUM(Sales)',tooltip=['MIN(First order)','MAX(Last order)','MIN(Begin)','MAX(Finish)'])
    e.configure_custom_tooltip('Drill',[dict(field='Period',bold=True),dict(text='    /    '),dict(field='SUM(Sales)'),
        dict(text='\nOrders   '),dict(field='MIN(First order)'),dict(text=' to '),dict(field='MAX(Last order)'),
        dict(text='\nSelect to drill down. A day returns to years.')])
    e.set_worksheet_rich_title('Drill',[dict(text='<MIN(Begin)>   –   <MAX(Finish)>',fontalignment='1',fontsize='12',bold=True)])
    clean(e,'Drill',pane_mark_style={'size':'1.48','mark-color':'#4e79a7','mark-labels-show':'true','has-stroke':'true','stroke-color':'#ffffff'})
    dashboard(e,[text('SINGLE SHEET DATE DRILL DOWN',9,4,681,51,20),
        zone('worksheet',11,59,677,402,name='Drill',show_title=True,fit='entire'),
        text('Drag across years or months to drill down. Select a day to reset.',73,461,611,32,10,'#666666')])
    e.add_dashboard_set_action(DASH,'Drill','Drill keys',event_type='on-select',caption='Show children',
        clear_option='keep-members',single_select=False,selection_mode='assign')


if __name__ == '__main__':
    build()
