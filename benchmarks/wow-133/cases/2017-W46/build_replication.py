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

W,H,DASH=800,600,'Top customers by order'

def model(hp,db,target):
    data=sql(db,'''select "Customer Name",sum("Sales"),count(distinct "Order ID"),sum("Profit")
        from @ group by 1 order by 2 desc''')
    data.sort(key=lambda r:(-r[1]/r[2],r[0]))
    rows=[]
    for n in range(1,21):
        for mode in ('Other','Show Names'):
            top=data[:n];rest=data[n:]
            if mode=='Other':
                rest=[('Other',sum(t[1] for t in rest),sum(t[2] for t in rest),sum(t[3] for t in rest))]
            for j,(s,v,k,p) in enumerate(top+rest):
                rows.append((str(n),mode,('  Top '+str(n)) if j<n else 'Other '+str(len(data)-n),
                    f'{j+1:03d}',s,v/k,k,'Profitable' if p>0 else 'Loss',('Who Is My Top Customer?' if n==1 else f'Who Are My Top {n} Customers?')))
    table(hp,target,'N choice:s|Listing:s|Group:s|Ranking:s|Customer:s|Basket:n|Orders:i|Outcome:s|Heading:s',rows)

def render(e):
    e.add_parameter('Select Top N Customers',datatype='integer',domain_type='range',min_value='1',max_value='20',granularity='1',default_value='10')
    params(e,{'Show Other or Names?':['Other','Show Names']})
    dim(e,'Show',"""IF [Listing]=[Parameters].[Show Other or Names?] AND INT([N choice])=[Parameters].[Select Top N Customers] THEN 'Yes' ELSE 'No' END""")
    fil=[dict(column='Show',values=['Yes'])]
    e.set_field_format('Basket','c$#,##0,K')
    dim(e,'Money',"'$'+(IF [Basket]>=1000 THEN STR(INT(ROUND([Basket]*100)/100000))+','+RIGHT('000'+STR(INT(ROUND([Basket]*100)/100)),3) ELSE STR(INT(ROUND([Basket]*100)/100)) END)+'.'+RIGHT('00'+STR(INT(ROUND([Basket]*100))%100),2)")
    e.add_worksheet('Question')
    e.configure_chart('Question',mark_type='Text',label='Heading',filters=fil)
    e.configure_custom_label('Question',[dict(field='Heading',fontsize=15,fontcolor='#333333'),dict(text='\nAnd which ones are ',fontsize=10,fontcolor='#555555'),dict(text='profitable',fontsize=10,fontcolor='#4E79A7'),dict(text=' or ',fontsize=10,fontcolor='#555555'),dict(text='unprofitable',fontsize=10,fontcolor='#F28E2B'),dict(text='?',fontsize=10,fontcolor='#555555')])
    e.configure_worksheet_style('Question',pane_cell_style={'font-size':'18'},disable_tooltip=True)
    n='Average order value'
    e.add_worksheet(n)
    e.add_calculated_field('Order word',"(IF [Orders]<1000 THEN STR(INT([Orders])) ELSE STR(INT([Orders]/1000))+','+RIGHT('000'+STR(INT([Orders])),3) END)+IF [Orders]=1 THEN ' time' ELSE ' times' END",datatype='string',role='dimension')
    e.configure_chart(n,mark_type='Bar',columns=['AVG(Basket)'],rows=['Group','Customer'],sort_field='Customer',sort_descending='AVG(Basket)',color='Outcome',
        color_map={'Profitable':'#4E79A7','Loss':'#F28E2B'},tooltip=['SUM(Orders)','ATTR(Money)','ATTR(Order word)'],filters=fil)
    e.configure_custom_tooltip(n,[dict(field='Customer',bold=True),
        dict(text='\nHas an average basket value of '),dict(field='ATTR(Money)'),dict(text=' and has purchased from us '),dict(field='ATTR(Order word)'),dict(text='.')])
    e.configure_worksheet_style(n,hide_row_field_labels=True,hide_sort_controls=True,pane_cell_style={'font-size':'9'},label_formats=[dict(field='AVG(Basket)',attr='text-format',value='*"$"#,##0,"K"')],axis_style={'per_field':[dict(field='AVG(Basket)',scope='cols',attr='title',value='Average Basket Value')]},header_formats=[dict(field='Group',attr='width',value='116'),dict(field='Customer',attr='width',value='127'),dict(field='Customer',attr='font-size',value='9'),dict(field='Group',attr='font-size',value='9')])
    dashboard(e,[sheet('Question',15,4,720,60),zone('paramctrl',207,66,178,46,parameter='Select Top N Customers',mode='typein'),zone('paramctrl',405,66,182,46,parameter='Show Other or Names?',mode='compact'),
        text('Top N Customers',10,113,116,25,9,'#333333'),text('Customer Names',132,113,126,25,9,'#333333'),zone('worksheet',12,138,776,405,name=n,show_title=False,fit='width'),text('@EmmaWhyte',4,554,110,36,9,'#999999'),text('#WorkoutWednesday',633,554,160,36,9,'#999999')])
if __name__=='__main__':build()
