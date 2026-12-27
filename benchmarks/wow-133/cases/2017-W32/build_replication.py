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

W,H,DASH=800,600,'Daily sales by year'

def model(hp,db,target):
    rows=sql(db,'''select "Order Date",sum("Sales") from @ group by 1 order by 1''')
    sums=defaultdict(float); output=[]
    for d,v in rows:
        sums[d.year]+=v
        output.append((date(2016,d.month,d.day),str(d.year),v,str(d)))
    render.years=sorted(sums)
    yr=max(sums);growth=sums[yr]/sums[yr-1]-1
    heading=f'In {yr} we sold ${sums[yr]:,.0f}   ({abs(growth):.0%} {chr(9650) if growth>=0 else chr(9660)} on the previous year)'
    table(hp,target,'Day:d|Season:s|Sales:n|Order day:s|Headline:s',[(*row,heading) for row in output])

def render(e):
    name='Year to date'
    palette=dict(zip(map(str,render.years),['#CED8E0','#F4DEC5','#ECCDD3']*((len(render.years)+2)//3)))
    palette[str(render.years[-1])]='#479991'
    e.set_field_format('Day','*mmm')
    e.add_worksheet('Summary')
    e.add_calculated_field('Latest','{ FIXED : MAX(INT([Season])) }')
    e.add_calculated_field('This total','{ FIXED : SUM(IF INT([Season])=[Latest] THEN [Sales] END) }',default_format='c$#,##0')
    e.add_calculated_field('Last total','{ FIXED : SUM(IF INT([Season])=[Latest]-1 THEN [Sales] END) }')
    e.add_calculated_field('Growth','ABS([This total]/[Last total]-1)',default_format='p0%')
    e.add_calculated_field('Arrow','IF [This total]>=[Last total] THEN "Δ" ELSE "▼" END',datatype='string',role='dimension')
    e.add_calculated_field('Year label','STR([Latest])',datatype='string',role='dimension')
    e.set_field_format('This total','c$#,##0');e.set_field_format('Growth','p0%')
    e.configure_chart('Summary',mark_type='Text',label='Year label',label_extra=['MIN(This total)','MIN(Growth)','Arrow'],label_runs=[dict(text='In ',fontsize=15),dict(field='Year label',fontsize=15),dict(text=' we sold ',fontsize=15),dict(field='MIN(This total)',fontsize=15),dict(text='   (',fontsize=10),dict(field='MIN(Growth)',fontsize=10),dict(text=' ',fontsize=10),dict(field='Arrow',fontsize=10),dict(text=' on the previous year)',fontsize=10)])
    e.configure_worksheet_style('Summary',disable_tooltip=True,pane_cell_style={'font-size':'17','text-align':'left'})
    e.add_worksheet(name)
    e.add_calculated_field('Cumulative','RUNNING_SUM(SUM([Sales]))',table_calc='Table',default_format='c$#,##0')
    e.add_calculated_field('Prior years','IF INT([Season])<[Latest] THEN [Sales] END')
    e.add_calculated_field('Current year','IF INT([Season])=[Latest] THEN [Sales] END')
    palette=dict(zip(map(str,render.years),['#4E79A7','#E49852','#DA4F63']*((len(render.years)+2)//3)))
    palette[str(render.years[-1])]='#70B7B2'
    e.add_calculated_field('Day shown',"RIGHT([Order day],2)+' '+LEFT(DATENAME('month',[Day]),3)+' '+[Season]",datatype='string',role='dimension')
    x='EXACTDATE(Day)';a='Past';b='Present'
    for k,field in [(a,'Prior years'),(b,'Current year')]:
        e.add_calculated_field(k,'RUNNING_SUM(SUM(['+field+']))',table_calc='Table',default_format='c$0,,"M"')
    for f in [a,b]:e.set_field_format(f,'c$0,,"M"')
    e.configure_layered_chart(name,columns=[x],rows=[a,b],table_calc_overrides={k:[dict(ordering_type='Field',ordering_field='EXACTDATE(Day)')] for k in [a,b,'Cumulative']},panes=[dict(axis=f,mark_type='Line',color='Season',color_map=palette,tooltip=['ATTR(Day shown)','Cumulative'],mark_style={'size':'1.05','mark-transparency':'65' if f==a else '255'}) for f in [a,b]])
    for j in (0,1):e.configure_custom_tooltip(name,[dict(field='ATTR(Day shown)',bold=True),dict(text='\nTotal sales: $'),dict(field='Cumulative')],pane_index=j)
    e.configure_worksheet_style(name,hide_table_dividers=True,hide_borders=True,axis_style={'encodings':[{'field': 'EXACTDATE(Day)', 'scope': 'cols', 'type': 'space', 'class': '0', 'attr': 'space', 'field-type': 'quantitative', 'major-origin': '#2016-01-01#', 'major-spacing': '2', 'major-units': 'months', 'range-type': 'fixed', 'min': '#2016-01-01#', 'max': '#2016-12-31#'},dict(field=b,scope='rows',fold='true',synchronized='true',**{'class':'0'})],'per_field':[dict(field=x,scope='cols',attr='title',value=' '),dict(field=a,scope='rows',attr='title',value='Running Sum of Sales'),dict(field=b,scope='rows',attr='display',value='false')]},label_formats=[dict(field=x,attr='text-format',value='*mmm')])
    dashboard(e,[sheet('Summary',12,5,776,47),sheet(name,14,54,773,536),*[text('■ '+str(y),708,440+j*20,78,20,10,('#70B7B2' if y==render.years[-1] else ['#CED8E0','#F4DEC5','#ECCDD3'][j%3])) for j,y in enumerate(render.years)]])
if __name__=='__main__':build()
