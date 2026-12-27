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
        hide_gridlines=True, hide_zeroline=True, hide_table_dividers=True, **style)


def fix(x, y):
    return {'x': {'min': str(x[0]), 'max': str(x[1])}, 'y': {'min': str(y[0]), 'max': str(y[1])}}


def string(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


W,H,DASH=650,600,'Rolling three-month sales'
COLORS={'Furniture':'#b7909f','Office Supplies':'#7bb19d','Technology':'#c4be68',
        'Future 1':'#c9c9c9','Future 2':'#bdbdbd','Future 3':'#b6b6b6'}


def model(hp,db,target):
    values=defaultdict(float)
    for c,d,v in query(db,'SELECT "Category","Order Date","Sales" FROM @table'):
        values[c,(d.year-2014)*12+d.month-1]+=v
    # Jan/Feb 2018 are empty calendar positions, not reported sales.
    assert len(values)==144
    data=[(c,date(2014+j//12,j%12+1,1),values.get((c,j))) for c in sorted({c for c,j in values}) for j in range(50)]
    extract(hp,target,[('Category','s'),('Month','d'),('Sales','n')],data)


def render(e):
    colors={'Office Supplies':'#55AD89','Furniture':'#BB7693','Technology':'#C3BC3F'}
    par='Target Date';key='[Parameters].[Target Date]'
    e.add_parameter(par,datatype='date',domain_type='range',min_value='#2014-03-01#',max_value='#2018-02-01#',default_value='#2018-02-01#',period_type='month',granularity='1')
    e.add_calculated_field('Selected month',key,datatype='date',role='dimension',field_type='quantitative')
    e.add_calculated_field('At date',"{ FIXED [Category] : SUM(IF [Month]<="+key+" AND [Month]>=DATEADD('month',-2,"+key+") THEN [Sales] END) }")
    e.add_calculated_field('Label category',"IF MIN([Month])="+key+" THEN ATTR([Category]) END",datatype='string',role='dimension')
    string(e,'Note',"IF "+key+">#2017-12-01# THEN 'Last sale in source: 30 Dec 2017. Partial window.' ELSE 'Categories ordered by sales' END")
    a='Rolling 3 Month Sales';b='Rolling through target'
    volume='WINDOW_SUM(SUM([Sales]),-2,0)'
    for f,expr in [(a,"IF MIN([Month])<=#2017-12-01# OR MIN([Month])<="+key+" THEN "+volume+" END"),(b,"IF MIN([Month])<="+key+" THEN "+volume+" END"),('Label sales',"IF MIN([Month])="+key+" THEN "+volume+" END")]:
        e.add_calculated_field(f,expr,table_calc='Rows',default_format='c"$"#,##0,.0K')
    e.set_field_format('Month','*YY-MMM')
    e.set_field_format('Sales','c"$"#,##0.00')
    e.set_field_format('At date','c"$"#,##0.00')
    x='EXACTDATE(Month)';n='Content'
    e.add_worksheet(n)
    e.configure_layered_chart(n,columns=[x],rows=[a,b],sort_descending='AVG(At date)',sort_field='Category',panes=[
       dict(axis=a,mark_type='Area',detail='Category',tooltip=['SUM(Sales)','AVG(At date)'],mark_style={'mark-transparency':'167','mark-color':'#999999'}),
       dict(axis=b,mark_type='Area',color='Category',color_map=colors,label='Label category',labels=['Label sales'],mark_style={'mark-transparency':'167','mark-labels-mode':'all','mark-labels-show':'true','mark-labels-cull':'false'})])
    e.configure_custom_label(n,[dict(field='Label category',bold=True,fontsize=8),dict(text='\n'),dict(field='Label sales',fontsize=8)],pane_index=1)
    ref=e.add_reference_line(n,axis_field=x,value_field='MIN(Selected month)',scope='per-pane',formula='minimum',label_type='none')
    e.configure_reference_line_style(n,ref.split("'")[1],{'line-visibility':'on','line-pattern-only':'dotted','stroke-size':'2','stroke-color':'#717171'})
    ax={'encodings':[{'field':x,'scope':'cols','min':'#2014-03-01#','max':'#2018-03-30#','range-type':'fixed','major-origin':'#2016-01-01#','major-units':'quarters','major-spacing':'2','minor-units':'quarters','minor-spacing':'1','minor-origin':'#2016-01-01#','attr':'space','class':'0','field-type':'quantitative','type':'space'}],
        'per_field':[dict(field=z,scope=s,attr='title',value='') for z,s in [(x,'cols'),(a,'rows')]]+[dict(field=b,scope='rows',attr='display',value='false')]}
    ax['encodings'] += [dict({'field':z,'class':'0','scope':'rows','min':'-7200','max':'299000','range-type':'fixed'},**({'fold':'true','synchronized':'true'} if z==b else {})) for z in [a,b]]
    ax['per_field'] += [dict(scope='cols',attr=k,value=v) for k,v in {'line-visibility':'on','line-pattern-only':'solid','stroke-color':'#1b1b1b','tick-color':'#1b1b1b'}.items()]
    e.configure_worksheet_style(n,hide_col_field_labels=True,hide_row_field_labels=True,hide_zeroline=True,hide_table_dividers=True,hide_sort_controls=True,disable_tooltip=True,axis_style=ax,
        label_formats=[dict(field=x,attr='text-format',value='*YY-MMM'),dict(field=a,attr='text-format',value='c"$"#,##0,K')],
        panes_style=[{},dict(datalabel_style={'text-align':'right','vertical-align':'center','font-size':'8','color':'#161616'})])
    e.add_worksheet('Title')
    e.add_calculated_field('Leader',"IF [At date]={FIXED : MAX([At date])} THEN [Category] END",datatype='string',role='dimension')
    e.configure_chart('Title','Text',color='ATTR(Leader)',color_map=colors,label='ATTR(Leader)')
    e.configure_custom_label('Title',[dict(text='#WorkoutWednesday',bold=True,fontsize=18)])
    clean(e,'Title',hide_axes=True,disable_tooltip=True,pane_cell_style={'text-align':'center','vertical-align':'center'},pane_datalabel_style={'text-align':'center','vertical-align':'center','color-mode':'match','font-size':'18','font-weight':'bold'})
    e.add_worksheet('Data window')
    e.configure_chart('Data window','Text',label='Note')
    clean(e,'Data window',hide_axes=True,disable_tooltip=True,pane_cell_style={'text-align':'center','vertical-align':'center'},pane_datalabel_style={'font-size':'9','color':'#6A6A6A','text-align':'center','vertical-align':'center'})
    def word(z,x,y,w,h,size,align='1',**kw):
        return zone('text',x,y,w,h,runs=[dict(text=z,font_size=size,font_alignment=align,font_color='#222222',**kw)])
    objects=[text(' ',0,0,W,H,1),sheet('Title',0,5,W,48),word('Rolling three month sales: a retrospective',0,49,W,39,14,bold=True,italic=True),sheet('Data window',0,81,W,24),
        sheet(n,0,104,628,424),zone('paramctrl',79,523,571,38,parameter=par,mode='slider',show_title=False),
        word('Created by:',5,562,181,33,9,'0'),word('Designed by: Luke Stanke, Rody Zakovich',220,562,426,33,9,'2')]
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='floating',sizing_mode='range',min_width=400,min_height=600,children=objects))
    e.set_active_dashboard(DASH)

if __name__ == '__main__':
    build()
