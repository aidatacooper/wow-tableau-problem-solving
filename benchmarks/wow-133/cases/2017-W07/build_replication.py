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
                info = model(hp, db, target)
        editor = connect(target)
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'


def select(e, name, options, default):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=options)


def gate(e, name, condition):
    e.add_calculated_field(name, f'IF {condition} THEN "Keep" ELSE "Skip" END',
                           datatype='string', role='dimension')
    return [dict(column=name, values=['Keep'])]


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


def heading(e, expr):
    e.add_calculated_field('Heading', expr, datatype='string', role='dimension')
    e.add_worksheet('Heading')
    e.configure_chart('Heading', mark_type='Text', label='Heading')
    e.configure_worksheet_style('Heading', disable_tooltip=True,
                                pane_cell_style={'font-size':'15','text-align':'left'})


def sync(first, second, shelf='rows'):
    return dict(encodings=[dict(field=second, scope=shelf, synchronized='true',
                                fold='true', **{'class':'0'})],
                per_field=[dict(field=first,scope='rows',attr='title',value=' '),dict(field='EXACTDATE(Period)',scope='cols',attr='title',value=' '),dict(field=second, scope=shelf, attr='display', value='false')])


W, H, DASH = 900, 700, 'Dynamic sales trellis'
GROUPS = {'Priority':'Order Priority', 'Region':'Region', 'Segment':'Customer Segment',
          'Ship Mode':'Ship Mode', 'Sub-Category':'Product Sub-Category', 'State':'State'}
LEVELS = ['Year','Quarter','Month']


def model(hp, db, target):
    from math import sqrt
    records = []
    for dim, column in GROUPS.items():
        for level in LEVELS:
            facts = db.execute_list_query(f'''SELECT "{column}", DATE_TRUNC('{level.lower()}',"Order Date"),
                    SUM("Sales") FROM {TABLE} GROUP BY 1,2''')
            final = max(t for _,t,_ in facts)
            amounts = {(k,t):v for k,t,v in facts}
            ordered = sorted({k for k,_,_ in facts}, key=lambda k:(-amounts.get((k,final),0),k))
            width = round(sqrt(len(ordered)))
            ceiling = max(amt for _,_,amt in facts)*({'Quarter':1.4,'Year':1.5,'Month':1.1}[level] if dim=='State' else 1.5 if dim=='Sub-Category' else 1.1)
            for n, label in enumerate(ordered):
                periods = sorted(t for k,t,_ in facts if k==label)
                mid = min(periods,key=lambda t:abs((t.year-2012)*12+t.month-1-{'Year':24,'Quarter':36,'Month':35}[level]))
                for t in periods:
                    value = amounts[label,t]
                    records.append((dim, level, str(n//width+1), str(n%width+1), label,
                                    date(t.year,t.month,t.day), value, ceiling,
                                    label if t==mid else None, value if t==periods[-1] else None))
    extract(hp, target, [('Breakdown','s'), ('Grain','s'), ('Band','s'), ('Panel','s'),
                         ('Member','s'), ('Period','d'), ('Sales','n'), ('Ceiling','n'),
                         ('Nameplate','s'), ('Last sale','n')], records)


def render(e,_):
    select(e,'Dimension',list(GROUPS),'State')
    select(e,'Date Level',LEVELS,'Quarter')
    f=gate(e,'Selection','[Breakdown]=[Parameters].[Dimension] AND [Grain]=[Parameters].[Date Level]')
    def dim(k,expr):
        e.add_calculated_field(k,expr,datatype='string',role='dimension')
    dim('Date label',"CASE [Grain] WHEN 'Year' THEN STR(YEAR([Period])) WHEN 'Quarter' THEN STR(YEAR([Period]))+' Q'+STR(DATEPART('quarter',[Period])) ELSE DATENAME('month',[Period])+' '+STR(YEAR([Period])) END")
    dim('Date key','STR([Period])')
    e.add_calculated_field('Axis year',"YEAR([Period]) + (MONTH([Period])-1)/12.0",default_format='n0')
    for k in ['Sales','Last sale']:e.set_field_format(k,'n#,##0')
    e.set_field_format('Ceiling','n0,K')
    n='Sales trends';e.add_worksheet(n)
    a='AVG(Ceiling)';b='SUM(Sales)';x='MIN(Axis year)'
    tip=['ATTR(Date label)','ATTR(Member)','SUM(Sales)']
    e.configure_layered_chart(n,columns=['Panel',x],rows=['Band',a,b],filters=f,panes=[
        dict(axis=a,mark_type='Text',label='Nameplate',detail='Date key',tooltip=tip,mark_style={'mark-labels-show':'true','mark-labels-cull':'false'}),
        dict(axis=b,mark_type='Line',path='Date key',detail='Member',tooltip=tip[:2],label='SUM(Last sale)',
            mark_style={'mark-color':'#5684B3','size':'0.40','mark-labels-show':'true','mark-labels-mode':'line-ends','mark-labels-line-first':'false','mark-labels-line-last':'true','mark-labels-cull':'false'})])
    e.configure_custom_label(n,[dict(field='Nameplate',bold=True,fontcolor='#C15A4F',fontname='Tableau Bold',fontsize=9)],pane_index=0)
    e.configure_custom_label(n,[dict(text='● ',fontsize=6,fontcolor='#5684B3'),dict(field='SUM(Last sale)',fontsize=7,fontcolor='#5684B3')],pane_index=1)
    for j in (0,1):
        e.configure_custom_tooltip(n,[dict(field='ATTR(Member)',bold=True),dict(text=' sold £'),dict(field=b,bold=True),dict(text=' in '),dict(field='ATTR(Date label)',bold=True)],pane_index=j)
    axis=sync(a,b)
    axis['encodings'].append({'field':x,'scope':'cols','type':'space','attr':'space','field-type':'quantitative','class':'0','major-origin':'2012','major-spacing':'4','min':2011.01,'max':2018.75,'range-type':'fixed','domain-expand':'false'})
    axis['per_field']+=[dict(field=k,scope=sc,attr='title',value='') for k,sc in [(a,'rows'),(x,'cols')]]
    e.configure_worksheet_style(n,axis_style=axis,hide_sort_controls=True,hide_col_field_labels=True,hide_row_field_labels=True,
        hide_gridlines=True,hide_zeroline=False,table_dividers=[dict(scope='cols',line_visibility='off'),dict(scope='rows',line_pattern='solid',stroke_color='#E1E1E1',div_level='1')],
        label_formats=[dict(field=k,attr='display',value='false') for k in ['Band','Panel']]+[dict(field=k,attr='font-size',value='8' if k==x else '7') for k in (x,a)],
        header_formats=[dict(field=a,attr='width',value='43'),dict(field=x,attr='height',value='26')],
        panes_style=[dict(datalabel_style={'text-align':'center','vertical-align':'center','font-weight':'bold','font-size':'9'}),dict(datalabel_style={'color-mode':'match','font-size':'7','font-family':'Tableau Light','vertical-align':'center','text-align':'right'})])
    def run(size,**kw):
        return dict(font_size=size,font_color='#333333',font_name='Tableau Book',font_alignment='0',**kw)
    header=zone('text',5,4,720,45,runs=[run(18,parameter='Date Level'),run(18,text='ly Sales Trends by '),run(18,parameter='Dimension')])
    subs=[]
    for cat in GROUPS:
        plural=cat[:-1]+'ies' if cat.endswith('y') else cat+'s'
        for grain in LEVELS:
            field=cat+' '+grain+' title'
            e.add_calculated_field(field,f"[Parameters].[Dimension]='{cat}' AND [Parameters].[Date Level]='{grain}'",datatype='boolean',role='dimension')
            vis=dict(field=field,initially_visible=(cat,grain)==('State','Quarter'))
            subs.append(zone('text',6,41,716,31,runs=[run(9,text=plural+' ordered from highest to lowest based on sales from the most recent '+grain.lower())],visibility=vis))
    dashboard(e,[text(' ',0,0,W,H,1),sheet(n,6,76,720,614),header,*subs,
                 zone('paramctrl',735,7,161,89,parameter='Date Level',mode='list'),
                 zone('paramctrl',735,99,161,167,parameter='Dimension',mode='list')])


if __name__ == "__main__":
    build()
