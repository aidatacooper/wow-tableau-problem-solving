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

W,H,DASH=600,650,'State and city profitability'

def model(hp,db,target):
    rows=[]
    for group,label in [("'All states'",'"State"'),('"State"','"City"')]:
        for scope,place,s,p in sql(db,f'select {group},{label},sum("Sales"),sum("Profit") from @ group by 1,2'):
            rows.append((scope,place,place if scope=='All states' else scope,s,p,p/s,
                         'Loss' if p<0 else 'Above 15%' if p/s>=.15 else 'Profitable'))
    table(hp,target,'Scope:s|Place:s|Navigate:s|Sales:n|Profit:n|Margin:n|Result:s',rows)

def render(e):
    n='Sales vs Profit'
    dim(e,'State','[Navigate]')
    dim(e,'City','[Place]')
    dim(e,'City data',"IF [Scope]='All states' THEN 'No' ELSE 'Yes' END")
    e.add_calculated_field('State sales',"{ FIXED [State] : SUM(IF [Scope]<>'All states' THEN [Sales] END) }")
    e.add_calculated_field('State profit',"{ FIXED [State] : SUM(IF [Scope]<>'All states' THEN [Profit] END) }")
    e.add_calculated_field('Largest city',"{ FIXED [State] : MAX(IF [Scope]<>'All states' THEN [Sales] END) }")
    def aggstr(n,f):e.add_calculated_field(n,f,datatype='string',role='measure')
    overview='MIN({ EXCLUDE [State],[City] : COUNTD([State]) })>1'
    aggstr('Visible',"IF ("+overview+") AND SUM([Sales])<>MAX([Largest city]) THEN 'Skip' ELSE 'Keep' END")
    aggstr('Location','IF '+overview+' THEN ATTR([State]) ELSE ATTR([City]) END')
    aggstr('Headline',"IF "+overview+" THEN 'Sales vs. Profit by State' ELSE 'Sales vs. Profit for '+MIN([State]) END")
    aggstr('Instructions',"IF "+overview+" THEN 'Click a State to drill down to City level' ELSE 'Click blank space to return to all states' END")
    for f in ['Sales','Profit']:
        e.add_calculated_field(f+' shown','IF '+overview+' THEN MAX([State '+f.lower()+']) ELSE SUM(['+f+']) END',default_format='n#,##0')
    e.add_calculated_field('Profit ratio','[Profit shown]/[Sales shown]',default_format='p0.0%')
    e.add_worksheet(n)
    e.configure_chart(n,mark_type='Circle',columns=['Sales shown'],rows=['Profit shown'],detail='State',label='City',color='Profit ratio',
        filters=[dict(column='City data',values=['Yes']),dict(column='Visible',values=['Keep'])],
        tooltip=['Location','Headline','Instructions'])
    e.configure_custom_label(n,[dict(field='Location')])
    e.configure_custom_tooltip(n,[dict(field='Location',bold=True,fontsize=12),dict(text='\nSales:\t',fontcolor='#787878'),dict(field='Sales shown',bold=True),dict(text='\nProfit:\t',fontcolor='#787878'),dict(field='Profit shown',bold=True)])
    e.set_worksheet_rich_title(n,[dict(text='<Headline>',bold=True,fontsize=16,fontalignment='1'),dict(text='\n<Instructions>',fontsize=10,fontalignment='1')])
    e.configure_worksheet_style(n,pane_mark_style={'size':'0.95','mark-labels-show':'true','mark-labels-cull':'true','mark-transparency':'215','has-halo':'false','halo-color-selected':'#FFFFFF','halo-color':'#FFFFFF','has-stroke':'false','stroke-size':'0'},hide_table_dividers=True,axis_style=dict(per_field=[dict(field=f+' shown',scope=t,attr='title',value=f) for f,t in [('Sales','cols'),('Profit','rows')]]))
    dashboard(e,[zone('worksheet',0,0,W,H,name=n,show_title=True,fit='entire')])
    e.add_dashboard_action(DASH,'filter',source_sheet=n,target_sheet=n,fields=['State'],event_type='on-select',single_select=True,action_scope='datasource',caption='Drill into one state')
    e.add_dashboard_action(DASH,'highlight',source_sheet=n,target_sheet=n,fields=['State'],action_scope='worksheet',event_type='on-select',caption='All cities in the state')
    e.add_dashboard_action(DASH,'highlight',source_sheet=n,target_sheet=n,fields=['State'],event_type='on-select',caption='Keep all locations visible')
if __name__=='__main__':build()
