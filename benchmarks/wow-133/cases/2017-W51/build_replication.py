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

W,H,DASH=700,700,'State profit ratio'

def model(hp,db,target):
    import math
    records=[]
    totals={};points={}
    for d,state,x,y,s,p in sql(db,'''select date_trunc('month',"Order Date")::date,"State","Column","Row",sum("Sales"),sum("Profit")
        from @ where "State" is not null group by 1,2,3,4'''):
        totals[state,d.year,d.month]=(s,p);points[state]=(x,y)
    for state,(x,y) in sorted(points.items()):
        for year in sorted({k[1] for k in totals}):
            for m in range(1,13):
                s,p=totals.get((state,year,m),(None,None))
                for j in range(6):
                    angle=(j+.5)*math.pi/3
                    records.append((str(year),'Q'+str((m-1)//3+1),state,x+.466*math.cos(angle),8-y+.5*math.sin(angle),date(year,m,1),s/6 if s is not None else None,p/6 if p is not None else None,str(j),str(m).zfill(2)))
    table(hp,target,'Year:s|Quarter:s|State:s|Grid X:n|Grid Y:n|Month:d|Sales:n|Profit:n|Corner:s|Calendar month:s',records)

def render(e):
    n='States';hm='Heatmap';tr='Quarterly trend'
    ratio='Profit Ratio'
    e.add_calculated_field(ratio,'SUM([Profit])/SUM([Sales])',default_format='c+0%;-0%;+0%')
    e.add_calculated_field('Percent',"""(IF [Profit Ratio]>=0 THEN '+' ELSE '-' END) + STR(INT(ROUND(ABS([Profit Ratio])*100)))+'%'""",datatype='string',role='measure')
    def dim(k,f):e.add_calculated_field(k,f,datatype='string',role='dimension')
    dim('Real row',"IF ISNULL([Sales]) THEN 'Empty' ELSE 'Observed' END")
    observed=[dict(column='Real row',values=['Observed'])]
    dim('Period name',"[Year]+' '+[Quarter]")
    dim('Month label',"DATENAME('month',[Month])+' '+[Year]")
    e.set_field_format('Month','iLLLLL')
    e.add_calculated_field('Quarter key','YEAR([Month])*4+DATEPART("quarter",[Month])-1')
    e.add_calculated_field('Earliest','WINDOW_MIN(MIN([Quarter key]))-5',table_calc='Table')
    e.add_calculated_field('Latest','WINDOW_MAX(MAX([Quarter key]))+5',table_calc='Table')
    e.add_calculated_field('Availability','IF NOT ISNULL([Sales]) THEN 1.0 END')
    e.add_worksheet(n)
    x,y='AVG(Grid X)','AVG(Grid Y)'
    e.configure_layered_chart(n,rows=['Quarter',y],columns=['Year',x],filters=observed,panes=[
        dict(axis=y,mark_type='Polygon',path='Corner',detail='State',color=ratio,tooltip=['ATTR(Period name)','Percent','SUM(Profit)','SUM(Sales)'],mark_style={'has-stroke':'false'})])
    e.configure_custom_tooltip(n,[dict(field='State',fontsize='14',bold=True),dict(text='\n'),dict(field='ATTR(Period name)'),dict(text=' | '),dict(field='Percent')])
    def fixed(f,sc,lo,hi):
        return {'field':f,'scope':sc,'class':'0','attr':'space','field-type':'quantitative','type':'space','min':lo,'max':hi,'range-type':'fixed'}
    def style(page,ax,rows):
        e.configure_worksheet_style(page,color_style={'field':ratio,'palette':'sunrise_sunset_diverging_10_0','min':-1,'max':1},
            axis_style={'encodings':ax},hide_row_field_labels=True,hide_col_field_labels=True,hide_gridlines=True,hide_zeroline=True,hide_axes=True,hide_sort_controls=True,
            label_formats=[dict(field='Year',attr='font-size',value='9')]+([dict(field='Quarter',attr='font-size',value='9')] if rows else [dict(field='MONTH(Month)',attr='text-format',value='iLLLLL'),dict(field='MONTH(Month)',attr='font-size',value='8'),dict(field='MONTH(Month)',attr='text-orientation',value='0')]),
            header_formats=[dict(field='Year',attr='height',value='20')]+([dict(field='Quarter',attr='width',value='33')] if rows else [dict(field='MONTH(Month)',attr='height',value='20'),dict(field='Spacer',attr='width',value='33')]),
            table_dividers=[dict(scope='cols',line_pattern_only='solid',line_visibility='on',stroke_color='#E6E6E6',div_level='1'),dict(scope='rows',line_visibility='on' if rows else 'off',stroke_color='#E6E6E6',div_level='1')])
    style(n,[fixed(x,'cols',.5,12.5),fixed(y,'rows',-1,9)],True)
    dim('Spacer',"' '")
    e.add_worksheet(hm)
    e.configure_chart(hm,mark_type='Bar',columns=['Year','MONTH(Month)','AVG(Availability)'],rows=['Spacer'],color=ratio,tooltip=['ATTR(Month label)','Percent'])
    e.configure_custom_tooltip(hm,[dict(field='ATTR(Month label)'),dict(text=' | '),dict(field='Percent')])
    style(hm,[fixed('AVG(Availability)','cols',0,1)],False)
    e.configure_worksheet_style(hm,pane_mark_style={'size':'1.989','has-stroke':'true','stroke-color':'#FFFFFF'})
    e.add_worksheet(tr)
    q='MIN(Quarter key)'
    e.configure_layered_chart(tr,columns=[q],rows=[ratio],filters=observed,panes=[dict(axis=ratio,mark_type='Line',label=ratio,color=ratio,path='Period name',tooltip=['Percent','Earliest','Latest'])])
    e.configure_custom_tooltip(tr,[dict(field='Period name'),dict(text=' | '),dict(field='Percent')])
    for k,m in [('Earliest','min'),('Latest','max')]:
        ref=e.add_reference_line(tr,axis_field=q,value_field=k,scope='per-table',formula=m,label_type='none')
        e.configure_reference_line_style(tr,ref.split("'")[1],{'stroke-color':'#00000000','line-pattern-only':'none'})
    e.configure_worksheet_style(tr,hide_gridlines=True,hide_axes=True,hide_zeroline=True,hide_table_dividers=True,color_style={'field':ratio,'palette':'sunrise_sunset_diverging_10_0','min':-1,'max':1},
        axis_style={'encodings':[{'field':q,'scope':'cols','field-type':'quantitative','type':'space','attr':'space','class':'0','domain-expand':'false'}]},
        pane_mark_style={'mark-labels-show':'true','mark-labels-cull':'false','mark-labels-mode':'line-ends','mark-labels-line-first':'true','mark-labels-line-last':'true','mark-markers-mode':'automatic','size':'0.87'},
        pane_datalabel_style={'font-size':'9','color-mode':'match'})
    def tile(name,size,pad=0):return dict(type='worksheet',name=name,show_title=False,fit='entire',fixed_size=size,style={'padding-top':'0','padding-left':str(pad),'padding-right':'0','padding-bottom':'0'})
    def msg(s,size,w,bold=False,align='0'):return dict(type='text',fixed_size=w,runs=[dict(text=s,italic=False,font_size=size,font_alignment=align,font_color='#353535',bold=bold,font_name='Tableau Book')])
    heading=dict(type='container',direction='vertical',fixed_size=365,children=[msg('State by State Profit Ratio',17,47,True),msg('Click on a State to view monthly profit ratio',9,30)])
    head=dict(type='container',direction='horizontal',fixed_size=82,children=[heading,tile(tr,149),dict(type='color',worksheet=hm,field=ratio,show_title=True)])
    foot=dict(type='container',direction='horizontal',fixed_size=42,children=[msg('DESIGNED BY: @VizWiz',9,240),msg('#WorkoutWednesday Week 51',9,442,False,'2')])
    e.add_dashboard(DASH,700,700,layout=dict(type='container',direction='vertical',style={'padding-left':'7','padding-right':'7','padding-top':'6'},children=[head,tile(n,504),tile(hm,60),foot]))
    e.set_active_dashboard(DASH)
    e.add_dashboard_action(DASH,'filter',source_sheet=n,target_sheets=[hm,tr],fields=['State'],caption='Compare a state over time')
    e.add_dashboard_action(DASH,'highlight',source_sheet=n,target_sheet=n,fields=['State'],event_type='on-select')

if __name__=='__main__':build()
