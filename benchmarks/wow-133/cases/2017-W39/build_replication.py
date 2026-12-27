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

W,H,DASH=980,720,'Contributions by category'

def model(hp,db,target):
    totals=defaultdict(dict)
    for y,m,c,s,v in sql(db,'''select extract(year from "Order Date")::int,extract(month from "Order Date")::int,
            "Product Category","Product Sub-Category",sum("Sales") from @ group by 1,2,3,4'''):
        totals[y,c,m][s]=v
    def ratio(d):
        return max(d.values())/sum(d.values())
    marks=[]
    for (y,c,m),d in sorted(totals.items()):
        r=ratio(d);delta=r-ratio(totals[y,c,1])
        marks.append((str(y),c,date(y,m,1),max(d,key=d.get),r,delta,sum(d.values()),max(d.values()),date(y,m,1).strftime('%B %Y'),None,m))
        if m==12:marks.append((str(y),c,date(y,m,1),max(d,key=d.get),r,None,sum(d.values()),max(d.values()),date(y,m,1).strftime('%B %Y'),delta,14))
    table(hp,target,'Year:s|Category:s|Month:d|Leader:s|Share:n|Change:n|Amount:n|Best:n|Period:s|End:n|X:i',marks)

def render(e):
    name='Relative to January'
    e.add_calculated_field('Calendar month','DATEPART(\'month\',[Month])',datatype='integer',role='dimension',field_type='quantitative')
    e.add_calculated_field('Point','[X]',datatype='integer',role='dimension',field_type='quantitative')
    for k in ['Change','End']:
        e.add_calculated_field(k+' text',"IF ["+k+"]>=0 THEN '+' ELSE '' END+STR(INT(ROUND(["+k+"]*100)))+'%'",datatype='string',role='dimension')
    e.add_worksheet(name)
    for f in ('Share','Change','End'):e.set_field_format(f,'p0%' if f=='Share' else 'p+0%;-0%;+0%')
    for f in ('Amount','Best'):e.set_field_format(f,'n#,##0')
    e.configure_layered_chart(name,columns=['Year','Point'],rows=['Category','SUM(Change)','SUM(End)'],panes=[
       dict(axis='SUM(Change)',mark_type='Line',tooltip=['ATTR(Change text)','ATTR(Leader)','SUM(Share)','SUM(Amount)','SUM(Best)','ATTR(Period)'],mark_style={'mark-color':'#333333','size':'0.65'}),
       dict(axis='SUM(End)',mark_type='Text',label='SUM(End)',tooltip=['ATTR(End text)'],mark_style={'mark-labels-show':'true','mark-color':'#333333'})])
    e.configure_worksheet_style(name,hide_gridlines=True,hide_col_field_labels=True,hide_row_field_labels=True,
      header_formats=[dict(field=f,attr='display',value='false') for f in ['SUM(End)','Point']],
      pane_datalabel_style={'text-align':'right','vertical-align':'center','font-size':'9','font-weight':'bold'},
      axis_style={'per_field':[dict(field='SUM(Change)',scope='rows',attr='title',value=' ')],'encodings':[dict(field='Point',scope='cols',range_type='fixed',min=0,max=16.2,**{'class':'0'})]})
    e.configure_custom_tooltip(name,[dict(text='In '),dict(field='ATTR(Period)'),dict(text=', '),dict(field='ATTR(Leader)',bold=True),dict(text=' led the '),dict(field='Category'),dict(text=' category, accounting for '),dict(field='SUM(Share)'),dict(text=' of $'),dict(field='SUM(Amount)'),dict(text=' in sales ($'),dict(field='SUM(Best)'),dict(text=').\nThe change in share is '),dict(field='ATTR(Change text)'),dict(text=' vs. January '),dict(field='Year'),dict(text='.')],pane_index=0)
    e.configure_custom_tooltip(name,[dict(field='Category',bold=True),dict(text='  /  December '),dict(field='Year'),dict(text='\nChange vs. January: '),dict(field='ATTR(End text)')],pane_index=1)
    dashboard(e,[text('Given the % of sales that the maximum selling product sub-category contributes to the category in each year and month, how does that contribution change compared to January of each year?',9,4,963,68,12),sheet(name,8,78,963,594),text('DESIGNED BY: Andy Kriebel      /      #WorkoutWednesday',12,675,956,38,10)])
if __name__=='__main__':build()
