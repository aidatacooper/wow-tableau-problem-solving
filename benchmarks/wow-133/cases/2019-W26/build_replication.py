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

TABLE = '"Extract"."Extract"'
TEAL = '#009999'
INK = '#253444'


def query(db, fields, tail=''):
    return db.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def packed(hp, target, fields, rows):
    extract(hp, target, [(f.split(':')[0], f.split(':')[1] if ':' in f else 's')
                         for f in fields.split('|')], rows)


def param(e, name, default, values):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=values)


def control(name, x, y, w=178):
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='compact')


def dim(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


def kept(e, test):
    dim(e, 'Visible', 'IF ' + test + ' THEN "Yes" ELSE "No" END')
    return [dict(column='Visible', values=['Yes'])]


def chart(e, name, kind, **kw):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type=kind, **kw)


def style(e, name, **kw):
    opts = dict(hide_gridlines=True, hide_col_field_labels=True, hide_row_field_labels=True,
                hide_zeroline=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **{**opts, **kw})


def hide(*fields):
    return {'per_field': [dict(field=f, scope=scope, attr='display', value='false')
                          for scope, f in fields]}


def action(e, sheet_name, field, parameter, event='on-select', aggregation='attr'):
    e.add_dashboard_action(DASH, 'parameter', source_sheet=sheet_name,
                           source_field=field, target_parameter=parameter,
                           aggregation=aggregation, event_type=event)


def heading(title, width=None, size=18):
    return text(title, 14, 10, width or W-28, 48, size, TEAL)



W, H, DASH = 600, 500, 'Sales snapshot'
SUBS = ['Accessories','Appliances','Art','Binders','Bookcases','Chairs','Copiers','Envelopes',
        'Fasteners','Furnishings','Labels','Machines','Paper','Phones','Storage','Supplies','Tables']
COLORS = {'Current':'#49525e','Previous':'#8b9598','Older':'#ffffff'}


def model(hp, db, target):
    raw=query(db,'"Order Date","Segment","Sub-Category","Sales"')
    packed(hp,target,'Day:d|Audience|Product|Revenue:n',[(date(d.year,d.month,d.day),a,b,v) for d,a,b,v in raw])


def render(e):
    param(e,'Time Period','YTD',['YTD','QTD','MTD'])
    param(e,'Segment','All Segments',['All Segments','Consumer','Corporate','Home Office'])
    param(e,'Sub-Category','All Sub-Categories',['All Sub-Categories']+SUBS)
    param(e,'Clock','Today minus 1 year',['Today minus 1 year','Last order'])
    calc=e.add_calculated_field
    def calendar(n,f):calc(n,f,datatype='date',role='dimension')
    calendar('As of',"IF [Parameters].[Clock]='Last order' THEN { FIXED : MAX([Day]) } ELSE DATEADD('year',-1,TODAY()) END")
    calendar('Start',"CASE [Parameters].[Time Period] WHEN 'YTD' THEN DATETRUNC('year',[As of]) WHEN 'QTD' THEN DATETRUNC('quarter',[As of]) ELSE DATETRUNC('month',[As of]) END")
    calendar('Prior start',"CASE [Parameters].[Time Period] WHEN 'YTD' THEN DATEADD('year',-1,[Start]) WHEN 'QTD' THEN DATEADD('quarter',-1,[Start]) ELSE DATEADD('month',-1,[Start]) END")
    calendar('History start',"CASE [Parameters].[Time Period] WHEN 'YTD' THEN DATEADD('year',-2,[Start]) WHEN 'QTD' THEN DATEADD('month',-17,DATETRUNC('month',[As of])) ELSE DATEADD('day',-120,[As of]) END")
    calendar('Bucket',"IF [Parameters].[Time Period]='MTD' THEN [Day] ELSE DATETRUNC('month',[Day]) END")
    seg="([Parameters].[Segment]='All Segments' OR [Audience]=[Parameters].[Segment])"
    cat="([Parameters].[Sub-Category]='All Sub-Categories' OR [Product]=[Parameters].[Sub-Category])"
    both=seg+' AND '+cat
    for name,test in [('Current',both),('Total','TRUE'),('Segment amount',seg),('Product amount',cat),('Previous',both)]:
        scope='[Day]>=[Prior start] AND [Day]<[Start]' if name=='Previous' else '[Day]>=[Start] AND [Day]<=[As of]'
        calc(name,'{ FIXED : SUM(IF '+scope+' AND '+test+' THEN [Revenue] END) }')
    for field,amount in [('Segment share','Segment amount'),('Product share','Product amount'),('Combined','Current')]:
        calc(field,'ZN(['+amount+'])/[Total]')
    dim(e,'Phase',"IF [Day]>=[Start] THEN 'Current' ELSEIF [Day]>=[Prior start] THEN 'Previous' ELSE 'Older' END")
    series=kept(e,'[Day]>=[History start] AND [Day]<=[As of] AND '+both)
    dim(e,'Direction',"IF ISNULL([Total]) THEN 'Unavailable' ELSEIF ZN([Current])>ZN([Previous]) THEN 'Up' ELSEIF ZN([Current])<ZN([Previous]) THEN 'Down' ELSE 'Same' END")
    dim(e,'Period label',"' Sales '+[Parameters].[Time Period]")
    dim(e,'Change',"IF ISNULL([Total]) THEN '' ELSEIF ZN([Previous])=0 THEN 'N/A ' ELSEIF ZN([Current])=[Previous] THEN '▬ ' ELSE (IF ZN([Current])>[Previous] THEN '▲ ' ELSE '▼ ' END)+STR(INT(ROUND(100*ABS(ZN([Current])/[Previous]-1),0)))+'% ' END")
    calc('Visible sales','IF NOT ISNULL([Total]) THEN ZN([Current]) END')
    e.set_field_format('Visible sales','*"$"#,##0')
    white='#f5f5f5';ink='#49525e';wall='#00000000'
    def fmt(n,**opts):
        style(e,n,**dict(dict(hide_axes=True,hide_gridlines=True,hide_band_color=True,hide_borders=True,hide_table_dividers=True,
               disable_tooltip=True,background_color=wall),**opts))
    def mark(sz,**args):return dict(fontcolor=white,fontsize=sz,fontalignment='1',bold=True,fontname='Tableau Bold',**args)
    card='KPI';spark='Sales history'
    chart(e,card,'Square',color='Direction',color_map={'Up':'#4e79a7','Down':'#f28e2b','Same':'#d9d9d9','Unavailable':'#d9d9d9'},
        label='AVG(Visible sales)',label_extra=['Change','Period label'],
        tooltip=['AVG(Previous)','AVG(Current)','AVG(Total)','AVG(Segment share)','AVG(Product share)','AVG(Combined)','MIN(As of)'])
    e.configure_custom_label(card,[mark(30,field='AVG(Visible sales)'),mark(9,field='Period label'),dict(text='\n'),
        mark(10,field='Change'),mark(9,text='from prior period')])
    fmt(card,background_color='#d9d9d9',pane_mark_style={'size':'4.4','mark-labels-cull':'false','mark-labels-show':'true'},
        pane_datalabel_style={'vertical-align':'center','text-align':'center','color':white,'color-mode':'user'})
    for nm in ['Segment share','Product share','Combined']:e.set_field_format(nm,'p0%')
    calendar('First prior','{ FIXED : MIN(IF [Day]>=[Prior start] AND [Day]<=[As of] AND '+both+' THEN [Bucket] END) }')
    calc('Earlier','IF [Day]<[Prior start] OR [Bucket]=[First prior] THEN [Revenue] END')
    calc('Prior and now','IF [Day]>=[Prior start] THEN [Revenue] END')
    calc('Now','IF [Day]>=[Start] THEN [Revenue] END')
    time='EXACTDATE(Bucket)';whole='SUM(Earlier)';bothline='SUM(Prior and now)';now='SUM(Now)'
    e.add_worksheet(spark)
    e.configure_layered_chart(spark,columns=[time],rows=['Multiple Values',now],filters=series,
        panes=[dict(axis='Multiple Values',mark_type='Line',color='Measure Names',measure_values=[whole,bothline],
                color_map={whole:COLORS['Older'],bothline:COLORS['Previous']},mark_style={'size':'0.6'}),
               dict(axis=now,mark_type='Line',mark_style={'mark-color':COLORS['Current'],'size':'0.65'})])
    fmt(spark)
    calc('Track','1.0')
    def title(n,pattern):
        e.set_worksheet_rich_title(n,[dict(text=pattern,fontcolor=white,fontsize=8,bold=True,fontname='Tableau Bold',fontalignment='1')])
    for name,driver in [('Segment share','Segment'),('Product share','Sub-Category')]:
        a='AVG(Track)';b='AVG('+name+')';e.add_worksheet(name)
        e.configure_layered_chart(name,axis_shelf='cols',columns=[a,b],panes=[
          dict(axis=a,mark_type='Bar',mark_style={'mark-color':white,'size':'0.73'}),
          dict(axis=b,mark_type='Bar',label=b,mark_style={'mark-color':ink,'size':'0.73','mark-labels-show':'true','mark-labels-cull':'false'})])
        fmt(name,axis_style={'encodings':[{'class':'0','field':a,'type':'space','scope':'cols','min':0,'max':1,'range-type':'fixed'}]},
            panes_style=[{},dict(datalabel_style={'text-align':'center','font-size':'8','color':'#ffffff','color-mode':'user'})])
        title(name,'% Total Sales in <[Parameters].['+driver+']>')
    chart(e,'Combined share','Text',label='AVG(Combined)')
    e.configure_custom_label('Combined share',[mark(24,field='AVG(Combined)')])
    fmt('Combined share',pane_cell_style={'text-align':'center','vertical-align':'center'})
    title('Combined share','% Sales in <[Parameters].[Segment]> & <[Parameters].[Sub-Category]>')
    def controlbox(name,size,show=True):
        return dict(type='paramctrl',parameter=name,mode='compact',fixed_size=size,show_title=show,style={'background-color':'#00000000'})
    def vis(name,size,title=False):
        return dict(type='worksheet',name=name,show_title=title,fit='entire',fixed_size=size,style={'background-color':'#00000000'})
    def select(name,size):
        return [dict(type='text',fixed_size=20,runs=[dict(text=name,bold=True,font_color=white,font_size=9,font_name='Tableau Bold',font_alignment='1')]),
             controlbox(name,23,False),dict(type='empty',fixed_size=size-43)]
    items=[dict(type='container',direction='horizontal',fixed_size=29,children=[
        controlbox('Clock',156,False),dict(type='empty')]),*select('Time Period',51),vis(spark,65),
        *select('Segment',45),vis('Segment share',56,True),dict(type='empty',fixed_size=25),*select('Sub-Category',52),vis('Product share',75,True),
        vis('Combined share',102,True)]
    panel=zone('container',393,0,207,500,direction='vertical',children=items,
          style={'background-color':'#0000001b','padding-left':'4','padding-right':'4'})
    def by(txt,y):
        return zone('text',7,y,298,16,runs=[dict(text=txt,font_size=8,font_color=white,font_name='Tableau Bold',bold=True,font_alignment='0')])
    dashboard(e,[sheet(card,0,0,600,500),by('#WORKOUTWEDNESDAY2019 WEEK 26',462),by('BY: @ANNUJACKSON',478),panel])
    e.add_dashboard_toggle_button(DASH,[spark,'Segment share','Product share','Combined share'],
        target_parameters=['Time Period','Segment','Sub-Category','Clock'],initially_hidden=True,use_default_icons=True,
        position=dict(x=556,y=3,w=41,h=40))


if __name__ == "__main__":
    build()
