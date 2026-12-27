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


def text(title, x, y, w, h, size=12, color='#253342',**kw):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color,**kw)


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
        hide_gridlines=True, hide_zeroline=True, hide_band_color=True, table_dividers=[dict(scope='rows',line_pattern='solid',stroke_color='#F1F1F1')] if name!='Calendar' else None, **style)


def fix(x, y):
    return {'x': {'min': str(x[0]), 'max': str(x[1])}, 'y': {'min': str(y[0]), 'max': str(y[1])}}


def string(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


from calendar import monthrange
W,H,DASH=600,700,'Sub-category sales change'
COLORS={'Prior Month':'#8cc2a8','Most Recent Month':'#278d80'}


def model(hp,db,target):
    from math import fsum
    daily=defaultdict(lambda:defaultdict(list))
    for d,sub,sales in query(db,'SELECT "Order Date","Sub-Category","Sales" FROM @table'):
        daily[date(d.year,d.month,d.day)][sub].append(sales)
    def period(start,last):
        totals=defaultdict(list)
        dates=[]
        for day in range(1,min(last,monthrange(start.year,start.month)[1])+1):
            dt=start.replace(day=day)
            if dt in daily:
                dates.append(dt)
                for s,values in daily[dt].items():
                    totals[s].extend(values)
        if not dates:
            return {},'No orders'
        span=' - '.join(f'{d.month}/{d.day}/{d.year}' for d in (min(dates),max(dates)))
        return {s:fsum(values) for s,values in totals.items()},span
    def change(p,q):
        return q/p-1 if p and q is not None else 0.
    rows=[]
    dt=latest=min(daily)
    while dt<=max(daily):
        if dt in daily:
            latest=dt
        start=latest.replace(day=1)
        prior,a=period((start-timedelta(days=1)).replace(day=1),latest.day)
        recent,b=period(start,latest.day)
        ordered=sorted(set(prior)|set(recent),
            key=lambda s:(change(prior.get(s),recent.get(s)),-recent.get(s,0),-prior.get(s,0),s))
        for pos,s in enumerate(ordered,1):
            p,q=prior.get(s),recent.get(s)
            growth=change(p,q)
            for name,v in zip(COLORS,[p,q]):
                if v is not None:
                    rows.append((dt,s,name,v,growth,-float(pos),a,b,s+' / '+name,f'${v:,.0f}'))
        dt+=timedelta(days=1)
    extract(hp,target,[('Cutoff','d'),('Sub-Category','s'),('Period','s'),('Sales','n'),('Change','n'),('Rank','n'),
        ('Prior dates','s'),('Recent dates','s'),('Dot','s'),('Value text','s')],rows)


def render(e):
    e.add_parameter('Set Max Order Date',datatype='date',default_value='#2017-03-13#',domain_type='range',
        min_value='#2014-01-03#',max_value='#2017-12-30#',granularity='1',period_type='day')
    keep=select(e,'[Cutoff]=[Parameters].[Set Max Order Date]')
    e.set_field_format('Sales','n" ";" ";" "')
    e.add_calculated_field('Period sales','[Sales]',default_format='c$#,##0')
    for name in ['Prior','Recent']:
        string(e,name+' heading',"REPLACE(["+name+" dates], ' - ', '-')")
    e.set_field_format('Change','p+0.0%;-0.0%;+0.0%')
    e.add_worksheet('Calendar')
    e.configure_chart('Calendar',mark_type='Text',filters=keep,label='Prior heading',label_extra=['Recent heading'],
        label_runs=[dict(text='Orders between ',fontsize=10),dict(field='Prior heading',fontsize=10,fontcolor=COLORS['Prior Month'],bold=True),dict(text=' and ',fontsize=10),
                    dict(field='Recent heading',fontsize=10,fontcolor=COLORS['Most Recent Month'],bold=True)])
    clean(e,'Calendar',disable_tooltip=True,pane_cell_style={'text-align':'center','vertical-align':'center'})
    for k,t in [('Before','Prior Month'),('After','Most Recent Month')]:
        e.add_calculated_field(k,'{ FIXED [Cutoff],[Sub-Category] : SUM(IF [Period]="'+t+'" THEN [Sales] END) }')
        e.set_field_format(k,'c$#,##0')
    e.add_worksheet('Months')
    e.add_set('Active dot','Dot',members=[])
    for where,condition in [('Decrease','<'),('Growth amount','>=')]:
        string(e,where,'IF [Active dot] AND [Period]="Most Recent Month" AND [Change]'+condition+'0 THEN [Value text] ELSE "" END')
    e.add_calculated_field('Right margin','[Sales]*1.15')
    tips=['MIN(Change)','MIN(Before)','MIN(After)','ATTR(Prior dates)','ATTR(Recent dates)','MAX(Right margin)']
    label_style={'mark-labels-show':'true','mark-labels-cull':'false'}
    e.configure_layered_chart('Months',columns=['SUM(Sales)','SUM(Period sales)'],rows=['Sub-Category'],axis_shelf='cols',filters=keep,
        sort_descending='MIN(Rank)',sort_field='Sub-Category',
        panes=[dict(axis='SUM(Sales)',mark_type='Line',path='Dot',label='ATTR(Growth amount)',tooltip=tips,mark_style={**label_style,'size':'0.36','mark-color':'#E6E6E6'}),
               dict(axis='SUM(Period sales)',mark_type='Circle',color='Period',color_map=COLORS,detail='Dot',label='ATTR(Decrease)',tooltip=tips,
                    mark_style={**label_style,'size':'0.96'})])
    pad=e.add_reference_line('Months',axis_field='SUM(Sales)',value_field='MAX(Right margin)',scope='per-table',formula='max',label_type='none',tooltip='')
    e.configure_reference_line_style('Months',pad.split("'")[1],{'line-visibility':'off','line-pattern-only':'none','fill-above':'#00000000','fill-below':'#00000000'})
    clean(e,'Months',hide_row_label='Sub-Category',header_formats=[dict(field='Sub-Category',attr='width',value='104'),dict(field='SUM(Sales)',attr='display',value='false')],
          panes_style=[dict(cell_style={'text-align':where,'vertical-align':'center'},
                    datalabel_style={'font-size':'8','color-mode':'user','color':'#0D6A67'}) for where in ['right','left']],
          axis_style={'per_field':[dict(field='SUM(Sales)',scope='cols',attr='title',value=' '),
                                 dict(field='SUM(Period sales)',scope='cols',attr='title',value='Sales (Last Two Periods)')]})
    e.configure_custom_tooltip('Months',[dict(field='Sub-Category',fontsize=12),dict(text='\n● ',fontcolor='#8cc2a8'),dict(field='ATTR(Prior dates)'),dict(text=' Sales:\t'),dict(field='MIN(Before)'),dict(text='\n● ',fontcolor='#278d80'),dict(field='ATTR(Recent dates)'),dict(text=' Sales:\t'),dict(field='MIN(After)'),dict(text='\nChange:\t',fontcolor='#888888'),dict(field='MIN(Change)')],pane_index=0)
    e.configure_custom_tooltip('Months',[dict(field='Sub-Category',fontsize=12),dict(text='\n● ',fontcolor='#8cc2a8'),dict(field='ATTR(Prior dates)'),dict(text=' Sales:\t'),dict(field='MIN(Before)'),dict(text='\n● ',fontcolor='#278d80'),dict(field='ATTR(Recent dates)'),dict(text=' Sales:\t'),dict(field='MIN(After)'),dict(text='\nChange:\t',fontcolor='#888888'),dict(field='MIN(Change)')],pane_index=1)
    e.add_worksheet('Growth')
    e.configure_chart('Growth',rows=['Sub-Category'],mark_type='Text',label='MIN(Change)',filters=keep,
                      sort_descending='MIN(Rank)',sort_field='Sub-Category')
    clean(e,'Growth',disable_tooltip=True,header_formats=[dict(field='Sub-Category',attr='width',value='104'),dict(attr='band-color',value='#FFFFFF',scope='rows')],label_formats=[dict(attr='band-color',value='#FFFFFF',scope='rows')],pane_cell_style={'text-align':'right','vertical-align':'center'})
    dashboard(e,[text('Sub-Category Sales Change in the Last Two Periods',22,1,556,41,14,bold=True),
        zone('paramctrl',192,51,216,60,parameter='Set Max Order Date',mode='slider'),sheet('Calendar',5,111,590,46),
        text('Sub-Category',0,183,104,34,9),text('Change',111,183,73,34,9),
        sheet('Growth',0,217,184,425),sheet('Months',184,162,416,537),
        *[z for i,(name,tone) in enumerate(COLORS.items()) for z in [zone('empty',249+140*i,665,14,14,style={'background-color':tone,'padding-top':'0','padding-bottom':'0','padding-left':'0','padding-right':'0'}),text(name,264+140*i,650,93+51*i,44,9,'#696969')]]])


    e.add_dashboard_action(DASH,'highlight',source_sheet='Months',target_sheets=['Months','Growth'],fields=['Sub-Category'],event_type='on-hover',caption='Emphasize the matching sub-category')
    e.add_dashboard_set_action(DASH,'Months','Active dot',event_type='on-hover',caption='Show latest sale',
        clear_option='exclude-all',single_select=True,selection_mode='assign')


if __name__ == '__main__':
    build()
