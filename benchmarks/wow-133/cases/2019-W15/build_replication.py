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



W, H, DASH = 600, 600, 'Weekly stock comparison'
PALETTE = {'Above':'#1170AA','Below':'#C85200'}


def model(hp,db,target):
    market=query(db,'"date",MAX("high"),MIN("low"),AVG("close")','GROUP BY 1 ORDER BY 1')
    month='January February March April May June July August September October November December'.split()
    weekday='Monday Tuesday Wednesday Thursday Friday Saturday Sunday'.split()
    def american(day):
        return f'{weekday[day.weekday()]}, {month[day.month-1]} {day.day}, {day.year}'
    packed(hp,target,'Key|Week:i|Trading:d|High:n|Low:n|Range:n|Close:n|Session',
        [(f'{n:03d}',n,day,h,l,h-l,c,american(day)) for n,(d,h,l,c) in enumerate(market,1)
         for day in [date(d.year,d.month,d.day)]])


def render(e):
    param(e,'Compare Against','Average Close',['Average Close','Date'])
    e.add_set('Chosen week','Key',members=[f'{j:03d}' for j in range(105,117)])
    e.add_calculated_field('Guide',"IF [Parameters].[Compare Against]='Date' THEN { FIXED : MAX(IF [Chosen week] THEN [Week] END) } END")
    param(e,'Multiple weeks','Last week',['Last week','Published mean'])
    e.add_calculated_field('Reference',"IF [Parameters].[Compare Against]='Average Close' THEN { FIXED : AVG([Close]) } ELSEIF [Parameters].[Multiple weeks]='Published mean' THEN { FIXED : AVG(IF [Chosen week] THEN [Close] END) } ELSE { FIXED : MAX(IF [Week]=[Guide] THEN [Close] END) } END")
    dim(e,'Comparison',"IF [Close]>=[Reference] THEN 'Above' ELSE 'Below' END")
    dim(e,'Close colour',"IF AVG([Close])>=AVG([Reference]) THEN 'Above' ELSE 'Below' END")
    for name in ('High','Low','Close'): e.set_field_format(name,'*0.00')
    e.set_field_format('Reference','*0.0')
    price='Prices';zoom='Week range'
    for n,op in [('Above','>='),('Below','<')]:
        k='Weeks '+n
        e.add_calculated_field(k,'IIF([Close]'+op+'[Reference],1,0)')
        v='SUM('+k+')'
        chart(e,n,'Text',label=v,label_extra=['AVG(Reference)'])
        def line(**opts):return dict(fontcolor=PALETTE[n],fontalignment='1',**opts)
        e.configure_custom_label(n,[line(field=v,fontsize=18),line(text=' weeks',fontsize=18),line(text='\n'),line(text=n+' ',fontsize=9),line(field='AVG(Reference)',fontsize=9)])
        style(e,n,hide_table_dividers=True,hide_axes=True,pane_cell_style={'text-align':'center','vertical-align':'center'})
        e.configure_custom_tooltip(n,[line(text=n+': '),line(field=v),line(text=' weeks at '),line(field='AVG(Reference)')],show_buttons=False)
    x='MAX(Week)';y='Multiple Values';c='AVG(Close)';low='MIN(Low)';span='MIN(Range)';high='MAX(High)'
    tip=['Session',high,low,c,'AVG(Reference)','AVG(Guide)']
    e.add_worksheet(price)
    e.configure_layered_chart(price,columns=[x],rows=[y,c],panes=[
        dict(axis=y,mark_type='Area',path='Key',color='Measure Names',measure_values=[span,low],
             color_map={span:'#d4d4d4',low:'#ffffff'},tooltip=tip,mark_style={'mark-transparency':'255'}),
        dict(axis=c,mark_type='Line',path='Key',color='Close colour',color_map=PALETTE,tooltip=tip,
             mark_style={'size':'0.01','mark-markers-mode':'all','has-halo':'false'})])
    for axis,value in [(c,'AVG(Reference)'),(x,'AVG(Guide)')]:
        line=e.add_reference_line(price,axis_field=axis,value_field=value,formula='average',label_type='none')
        e.configure_reference_line_style(price,line.split("'")[1],{'stroke-color':'#818181','stroke-size':'1','line-visibility':'on','line-pattern-only':'dotted','fill-above':'#00000000','fill-below':'#00000000'})
    def scale(field,scope,lo,hi):
        return {'field':field,'scope':scope,'class':'0','range-type':'fixed','type':'space','min':lo,'max':hi}
    common=dict(hide_axes=True,hide_gridlines=True,hide_zeroline=True,hide_borders=True,hide_table_dividers=True)
    style(e,price,**common,axis_style=dict(encodings=[scale(x,'cols',-14.9,324.8),scale(y,'rows',31.584,141.936)]))
    e.add_worksheet(zoom)
    e.configure_layered_chart(zoom,rows=[low,c],panes=[
        dict(axis=low,mark_type='GanttBar',size=span,detail='Key',tooltip=[high],mark_style={'mark-color':'#d4d4d4','size':'4.1'}),
        dict(axis=c,mark_type='Circle',detail='Key',color='Comparison',color_map=PALETTE,mark_style={'size':'0.34','has-stroke':'false'})])
    style(e,zoom,hide_axes=True,hide_gridlines=True,hide_zeroline=True,table_dividers=[{'scope':k,'stroke-color':'#cccccc','stroke-size':'1','line-visibility':'on'}for k in ('rows','cols')],axis_style=dict(encodings=[scale(low,'rows',31.584,141.936)]))
    e.set_window_state(zoom,zoom_entire_view=True)
    for j in range(2):
        e.configure_custom_tooltip(price,[dict(field='Session',fontsize=14,fontalignment='1'),
            dict(text='\nHigh: ',fontalignment='1'),dict(field=high,fontalignment='1'),dict(text='\nLow: ',fontalignment='1'),dict(field=low,fontalignment='1'),dict(text='\nClose: ',fontalignment='1'),dict(field=c,fontalignment='1'),dict(text='\n',fontalignment='1'),dict(fontalignment='1',sheet=dict(name=zoom,filter_fields=['Key'],maxwidth=100,maxheight=300))],pane_index=j,show_buttons=False)
    def titleblock(txt,x,y,w,h,sz,bold=False,italic=False,col='#141414'):
        return zone('text',x,y,w,h,runs=[dict(text=txt,font_alignment='0',font_size=sz,font_name='Tableau Bold' if bold else 'Tableau Book',bold=bold,italic=italic,font_color=col)])
    def foot(name,x,w):
        return titleblock(name,x,565,w,32,8,col='#777777')
    dashboard(e,[zone('empty',0,0,600,600,style={'background-color':'#ffffff'}),titleblock('TABLEAU STOCK MARKET',8,13,423,31,20,True),
        titleblock('How does the stock compare to the overall average or a date selected value?',8,46,440,19,9),
        titleblock('When comparing against Date click on the chart to change the date.',8,65,435,19,8,False,True),
        zone('paramctrl',454,9,138,70,parameter='Compare Against',mode='list'),
        sheet('Above',8,87,292,76),sheet('Below',300,87,292,76),sheet(price,8,167,584,393),
        foot('#WorkoutWednesday2019 Week 15',8,222),foot('Data | Tableau Stocks- Yahoo',229,212),foot('By: Lorna_Eden',462,99),foot('WoW',563,37)])
    e.add_dashboard_set_action(DASH,price,'Chosen week',event_type='on-select',caption='Choose closing price',clear_option='keep-members',single_select=False,selection_mode='assign')


if __name__ == "__main__":
    build()
