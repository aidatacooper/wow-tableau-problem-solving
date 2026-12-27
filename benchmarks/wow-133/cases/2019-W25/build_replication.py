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



W, H, DASH = 800, 800, 'KPI explorer'
METRICS = ['Sales', 'Profit', 'Profit Ratio', 'Discount', 'Quantity']


def format_value(metric, n):
    if metric in ('Sales','Profit'):
        return f'£{n:,.0f}'
    if metric=='Quantity':
        return f'{n:,.0f}'
    return f'{n:.0%}'


def model(hp, db, target):
    agg = defaultdict(lambda: [0.,0.,0.,0,0])
    for day,s,p,d,q in query(db,'"Order Date","Sales","Profit","Discount","Quantity"'):
        for key in [(day.year,0),(day.year,day.month)]:
            row = agg[key]
            for j,n in enumerate([s,p,d,q,1]):
                row[j] += n
    def values(key):
        s,p,d,q,count = agg[key]
        return [s,p,p/s,d/count,q]
    year = max(agg)[0]
    keys = sorted(k for k in agg if k[1])
    rows = []
    names='January February March April May June July August September October November December'.split()
    def small(metric,n):
        return format_value(metric,n).replace(',','')
    for j,metric in enumerate(METRICS):
        prev,cur = values((year-1,0))[j],values((year,0))[j]
        delta = (cur-prev)/abs(prev)
        series = [values(k)[j] for k in keys]
        for idx,((y,m),v) in enumerate(zip(keys,series)):
            label = small(metric,v) if v in [max(series),min(series)] else ''
            rows.append((metric,date(y,m,1),v,v if idx>=len(keys)-12 else None,
                label,cur,prev,delta,format_value(metric,cur),
                f'{delta:.0%}', 'Up' if delta>=0 else 'Down',small(metric,v),names[m-1]+' '+str(y),5-j,'▲' if delta>=0 else '▼'))
    packed(hp,target,'KPI|Month:d|Value:n|Recent:n|Peak|Latest:n|Previous:n|Rate:n|Total|Change|Trend|Monthly amount|Period|Rank:i|Direction',rows)


def render(e):
    param(e,'Metric','Sales',METRICS)
    filters=kept(e,'[KPI]=[Parameters].[Metric]')
    dark='#343434';up='#285b8a';down='#b4003b'
    def wh(n):
        style(e,n,hide_gridlines=True,hide_band_color=True,hide_borders=True,hide_table_dividers=True,
          pane_cell_style={'text-align':'center','vertical-align':'center'},disable_tooltip=True,
          label_formats=[dict(field='KPI',display='false')])
    n='Annual totals';m='Annual change'
    common=dict(columns=['KPI'],tooltip=['MAX(Rank)'])
    chart(e,n,'Text',label='Total',label_extra=['KPI'],**common)
    e.configure_custom_label(n,[dict(field='KPI',fontname='Tableau Bold',bold=True,fontcolor=dark,fontsize=14),
                                dict(text='\n'),dict(field='Total',fontname='Tableau Medium',fontsize=17,fontcolor=dark)])
    wh(n);e.set_computed_sort(n,'KPI','MAX(Rank)','DESC')
    chart(e,m,'Text',label='Change',label_extra=['Direction'],color='Trend',color_map={'Up':up,'Down':down},**common)
    e.configure_custom_label(m,[dict(field='Direction',fontsize=16),dict(field='Change',bold=True,fontsize=14,fontname='Tableau Bold')])
    wh(m);e.set_computed_sort(m,'KPI','MAX(Rank)','DESC')
    dim(e,'Selected','[Parameters].[Metric]')
    chart(e,'Active metric','Text',label='Selected')
    e.configure_custom_label('Active metric',[dict(field='Selected',fontsize=14,fontcolor=dark)])
    style(e,'Active metric',disable_tooltip=True,pane_cell_style={'text-align':'center','vertical-align':'center'})
    dim(e,'Usage',"'How to use:' +CHAR(10)+CHAR(10)+ 'Select a metric to see the trend over time.'")
    chart(e,'Guide','Text',label='Usage')
    style(e,'Guide',background_color='#ffffff',disable_tooltip=True,pane_cell_style={'font-size':'10','text-align':'left','vertical-align':'center','wrap':'on'})
    h='History';x='EXACTDATE(Month)';v='SUM(Value)';r='SUM(Recent)'
    e.add_worksheet(h)
    e.set_field_format('Month','*yyyy')
    tips=['ATTR(Monthly amount)','KPI','ATTR(Period)']
    e.configure_layered_chart(h,columns=[x],rows=[v,r],filters=filters,panes=[
        dict(axis=v,mark_type='Line',label='ATTR(Peak)',tooltip=tips,
             mark_style={'mark-color':'#898989','size':'0.01','mark-labels-show':'true','mark-labels-cull':'false'}),
        dict(axis=r,mark_type='Line',tooltip=tips,mark_style={'mark-color':'#000000','size':'1.0','mark-labels-show':'false'})])
    for j in (0,1):
        e.configure_custom_tooltip(h,[dict(field='KPI',bold=True,fontsize=10,fontcolor='#111e29'),dict(text='\n'),dict(text='\n'),
            dict(field='ATTR(Period)',fontsize=10,fontcolor='#111e29'),dict(text='\n'),dict(field='ATTR(Monthly amount)',bold=True,fontsize=15,fontcolor='#111e29')],pane_index=j,show_buttons=False)
    a=hide(('rows',v),('rows',r))
    a['encodings']=[{'class':'0','field':x,'scope':'cols','type':'space','field-type':'quantitative','attr':'space','major-spacing':'1','major-units':'years','major-origin':'#2015-01-01#'}]
    a['per_field']+=[dict(field=x,scope='cols',attr='title',value='')]
    style(e,h,hide_table_dividers=True,hide_borders=True,axis_style=a,hide_gridlines=True,hide_zeroline=True,
        label_formats=[dict(field=x,attr='font-size',value='7'),dict(field=x,attr='text-format',value='*yyyy')],
        panes_style=[dict(datalabel_style={'font-size':'7','font-weight':'bold','color':'#242424','color-mode':'user'}),{}])
    def block(txt,x,y,w,b,sz=8,bold=False):
        return zone('text',x,y,w,b,runs=[dict(text=txt,font_size=sz,bold=bold,font_name='Tableau Bold' if bold else 'Tableau Book',
                   font_alignment='0',font_color='#666666')])
    zones=[zone('empty',0,0,800,800,style={'background-color':'#ffffff'}),
           block('#WorkoutWednesday2019 at TCE - Feel the Burn',8,31,748,53,20,True),
           sheet(n,4,115,784,68),sheet(m,4,183,784,32),
           sheet('Active metric',214,228,372,44),sheet(h,8,274,784,486),
           block('#WorkoutWednesday2019 Week 25',8,766,284,30,7),block('Data | Superstore EU',356,766,208,30,7),
           block('By: Lorna_Eden',670,766,102,30,7),block('WoW',765,766,35,30,8,True),
           zone('container',508,28,292,78,direction='vertical',
                children=[dict(type='worksheet',name='Guide',fit='entire',show_title=False)])]
    dashboard(e,zones)
    e.add_dashboard_toggle_button(DASH,['Guide'],initially_hidden=True,use_default_icons=True,position=dict(x=761,y=10,w=28,h=30))
    for source in [n,m]:
        action(e,source,'KPI','Metric')

if __name__ == "__main__":
    build()
