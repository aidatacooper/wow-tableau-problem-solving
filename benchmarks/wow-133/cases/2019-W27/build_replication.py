"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from cwtwb import TWBEditor
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter,
                             SqlType, TableDefinition, TableName, Telemetry)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs' / 'replicated-workbook.twbx'


def inputs():
    rows = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    for row in rows:
        path = ROOT / row['file']
        if sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Locked input differs: ' + path.name)
    return [ROOT / r['file'] for r in rows]


def sql(db, query):
    table = next(t for t in db.catalog.get_table_names('Extract')
                 if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(query.replace('@', str(table)))


def write_model(hp, dest, spec, rows):
    types = {'t': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    cols = [TableDefinition.Column(k, types[t]) for k, t in
            (c.rsplit(':', 1) for c in spec.split('|'))]
    table = TableDefinition(TableName('Extract', 'Extract'), cols)
    with Connection(hp.endpoint, str(dest), CreateMode.CREATE_AND_REPLACE) as output:
        output.catalog.create_schema('Extract')
        output.catalog.create_table(table)
        with Inserter(output, table) as data:
            data.add_rows(rows)
            data.execute()


def choose(e, name, values, default=None):
    values = list(values)
    e.add_parameter(name, datatype='string', domain_type='list',
                    default_value=default if default is not None else values[0], allowed_values=values)


def dimension(e, name, expression):
    e.add_calculated_field(name, expression, datatype='string', role='dimension')


def keep(e, name, expression):
    dimension(e, name, "IF " + expression + " THEN 'Keep' ELSE 'Skip' END")
    return [dict(column=name, values=['Keep'])]


def box(kind, x, y, width, height, **fields):
    p = dict(x=round(x/W*100000), y=round(y/H*100000),
             w=round(width/W*100000), h=round(height/H*100000))
    return dict(type=kind, absolute=p, **fields)


def text(value, x, y, w, h, size=11, color='#333333', **kw):
    return box('text', x, y, w, h, text=value, font_size=size, font_color=color, **kw)


def view(name, x, y, w, h, fit='entire', **kw):
    return box('worksheet', x, y, w, h, name=name, show_title=False, fit=fit, **kw)


def control(name, x, y, w, h=60, mode='compact'):
    return box('paramctrl', x, y, w, h, parameter=name, mode=mode,style={'background-color':'#181818','color':'#E6E6E6'})


def assemble(e, children):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=children))
    e.set_active_dashboard(DASH)


def clean(e, name, **kw):
    options = dict(hide_col_field_labels=True, hide_row_field_labels=True,
                   hide_table_dividers=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **dict(options, **kw))


def build():
    paths = inputs()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        model_path = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(paths[INPUT])) as db:
                info = prepare(hp, db, model_path)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())
def chart(e,n,kind,x=None,y=None,**kw):
    e.add_worksheet(n)
    e.configure_chart(n,mark_type=kind,columns=x or [],rows=y or [],**kw)
    clean(e,n,hide_gridlines=True)
    return n


def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,clear_behavior='set-value',clear_value='s:LROOT:None',caption='Change '+param)

def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH=720,420,'margin'
INPUT=0
REQUIRED_PARAMS=["Period","Group","Length","Hover member"]

def prepare(hp,db,target):
    a=sql(db,'select * from @')
    g=defaultdict(lambda:[0.,0.])
    for d,s,r,c,v,p in a:
        t=d.to_date()
        for k,m in [('Week',t-timedelta(days=(t.weekday()+1)%7)),('Month',t.replace(day=1)),('Quarter',date(t.year,(t.month-1)//3*3+1,1))]:
            for h,j in [('Segment',s),('Category',c)]:
                q=g[k,h,m,j];q[0]+=v;q[1]+=p
    rows=[]
    for k in ['Week','Month','Quarter']:
        ds=sorted({m for u,h,m,j in g if u==k},reverse=True)
        for h in ['Segment','Category']:
            for i,m in enumerate(ds[:24]):
                for j in {j for u,z,t,j in g if z==h}:
                    v,p=g[k,h,m,j];v0,p0=g[k,h,ds[i+1],j] if i+1<len(ds) else [0,0]
                    val=p/v if v else None
                    rows.append((k,h,m,j,i+1,v,p,val,val-p0/v0 if v and v0 else None))
    write_model(hp,target,'Grain:t|Dimension:t|Date key:d|Member:t|Age:i|Sales:n|Profit:n|Ratio:n|Delta:n',rows)

def render(e,info):
    choose(e,'Period',['Month','Week','Quarter']);choose(e,'Group',['Segment','Category'])
    e.add_parameter('Length',datatype='integer',domain_type='range',default_value='12',min_value='2',max_value='16',granularity='1')
    free(e,'Hover member')
    s='[Grain]=[Parameters].[Period] AND [Dimension]=[Parameters].[Group]'
    e.add_calculated_field('All members','SUM([Profit])/SUM([Sales])')
    e.add_calculated_field('Selected',"IF [Member]=[Parameters].[Hover member] THEN [Ratio] END")
    dimension(e,'Focus',"IF [Member]=[Parameters].[Hover member] THEN 'Yes' ELSE 'No' END")
    for k in ['Ratio','All members','Selected']:e.set_field_format(k,'p0%')
    e.set_field_format('Delta','*"up "0%;"down "0%;0%')
    bg='#181818';fg='#E6E6E6'
    e.set_datasource_color_palette('Focus',{'Yes':'#FFAC54','No':fg})
    dimension(e,'Chart title',"[Parameters].[Group]+' Profit Ratio at a Glance'")
    dimension(e,'Subtitle',"'Current '+[Parameters].[Period]+' vs Prior '+[Parameters].[Period]+' and '+STR([Parameters].[Length])+'-'+[Parameters].[Period]+' Trend'")
    chart(e,'Summary title','Text',label='Chart title',label_extra=['Subtitle'])
    e.configure_custom_label('Summary title',[dict(field='Chart title',fontsize=14,bold=True,fontcolor=fg),dict(text='\n'),dict(field='Subtitle',fontsize=9,fontcolor=fg)])
    clean(e,'Summary title',hide_axes=True,background_color=bg,disable_tooltip=True,pane_cell_style={'text-align':'left','vertical-align':'center'})
    chart(e,'KPI','Text',y=['Member'],label='Member',label_extra=['MIN(Ratio)','MIN(Delta)'],color='Focus',color_map={'Yes':'#FFAC54','No':fg},filters=keep(e,'Current',s+' AND [Age]=1'))
    e.configure_custom_label('KPI',[dict(field='Member',fontsize=11),dict(text='\n'),dict(field='MIN(Ratio)',fontsize=16,bold=True),dict(text='   /   '),dict(field='MIN(Delta)',fontsize=11)])
    clean(e,'KPI',disable_tooltip=True,hide_band_color=True,hide_row_label='Member',background_color=bg,header_formats=[dict(field='Member',attr='display',value='false')])
    n='Trend';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['EXACTDATE(Date key)'],rows=['All members','MIN(Selected)'],filters=keep(e,'Window',s+' AND [Age]<=[Parameters].[Length]'),panes=[dict(axis=k,mark_type='Line',mark_style={'mark-color':color,'size':'1.1'}) for k,color in [('All members','#B4BDBE'),('MIN(Selected)','#FFAC54')]])
    clean(e,n,background_color=bg,hide_gridlines=True,disable_tooltip=True,header_formats=[dict(field='MIN(Selected)',attr='display',value='false')])
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='floating',style={'background-color':bg},children=[view('Summary title',11,3,697,49),control('Group',14,53,202,72),control('Period',240,53,172,72),control('Length',437,53,264,72,'slider'),text('Hover over a member to compare its margin with the overall trend',14,128,690,41,11,'#E6E6E6'),view('KPI',10,174,323,235),view(n,333,174,377,235)]))
    e.set_active_dashboard(DASH)
    route(e,'KPI','Member','Hover member','on-hover')


if __name__ == '__main__':
    build()
