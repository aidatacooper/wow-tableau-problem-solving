"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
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
    return box('paramctrl', x, y, w, h, parameter=name, mode=mode)


def assemble(e, children):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=children))
    e.set_active_dashboard(DASH)


def clean(e, name, **kw):
    options = dict(hide_col_field_labels=True, hide_row_field_labels=True,
                   hide_table_dividers=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **dict(options, **kw))


def heading(e, name, field, filters, size=15, tip=None, color='#374151'):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Text', label=field, filters=filters)
    e.configure_custom_label(name, [dict(field=field, fontsize=size, bold=True, fontcolor=color)])
    clean(e, name, hide_axes=True, hide_gridlines=True, disable_tooltip=not tip,
          pane_cell_style={'font-size': str(size), 'text-align':'left'})
    if tip:
        e.configure_custom_tooltip(name, tip)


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


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]

def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')

def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)


W,H,DASH=1000,800,'line switch'
INPUT=0
REQUIRED_PARAMS=["Style"]

def prepare(hp,db,target):
    # One row for each order line in the original extract. No union or join.
    a=sql(db,'select "Category","Order Date","Sales" from @')
    write_model(hp,target,'Category:t|Ordered:d|Sales:n',[(c,d.to_date(),v) for c,d,v in a])

def render(e,info):
    choose(e,'Style',['Step','Jump','Linear'])
    dimension(e,'Next',"CASE [Parameters].[Style] WHEN 'Step' THEN 'Jump' WHEN 'Jump' THEN 'Linear' ELSE 'Step' END")
    dimension(e,'Line type','[Parameters].[Style]')
    buttons=[]
    for mode in ['Step','Jump','Linear']:
        button=mode+' switch'
        e.add_calculated_field('Visible '+mode,"[Parameters].[Style]='"+mode+"'",datatype='boolean',role='dimension')
        e.add_worksheet(button)
        e.configure_chart(button,mark_type='Text',label='Line type',detail='Next')
        e.configure_custom_label(button,[dict(field='Line type',fontsize=11),dict(text='         ›',fontsize=14,bold=True,fontcolor='#555555')])
        clean(e,button,hide_axes=True,disable_tooltip=True,pane_cell_style={'text-align':'center'})
        buttons.append(view(button,854,39,130,34,visibility=dict(field='Visible '+mode,initially_visible=mode=='Step'),style={'border-color':'#BBBBBB','border-width':'1','border-style':'solid'}))
    def dt(n,s,t='date'):e.add_calculated_field(n,s,datatype=t,role='dimension')
    dt('Month',"DATETRUNC('month',[Ordered])")
    dt('First order',"{ FIXED [Category],[Month] : MIN([Ordered]) }")
    dt('Through',"{ FIXED [Category] : MAX([Month]) }")
    # Monthly sales are counted just once, independent of the first order date.
    e.add_calculated_field('Monthly sales','{ FIXED [Category],[Month] : SUM([Sales]) }',default_format='n#,##0')
    # Continuous time drives Tableau's natural ordering. End each step at
    # the last second of the month. The last month has only its start mark.
    dt('Displayed date',"""CASE [Line type]
    WHEN 'Step' THEN
     IF [Ordered]=[First order] OR [Month]=[Through] THEN DATETIME([Month])
     ELSE DATEADD('second',-1,DATETIME(DATEADD('month',1,[Month]))) END
    WHEN 'Jump' THEN DATEADD('day',IF [Ordered]=[First order] THEN -18 ELSE 18 END,DATETIME([Month]))
    ELSE DATETIME([Month]) END""",'datetime')
    dimension(e,'Month series',"""IF [Line type]='Jump' THEN DATENAME('month',[Month])+' '+STR(YEAR([Month])) ELSE [Category] END""")
    dimension(e,'Named month',"DATENAME('month',[Month])+' '+STR(YEAR([Month]))")
    e.add_calculated_field('Step dot',"IF [Line type]='Step' AND [Displayed date]=DATETIME([Month]) THEN [Monthly sales] END",default_format='n#,##0')
    e.set_field_format('Displayed date','*yyyy')
    n='Sales';e.add_worksheet(n)
    x='EXACTDATE(Displayed date)';a='MIN(Monthly sales)';b='MIN(Step dot)'
    e.configure_layered_chart(n,columns=[x],rows=['Category',a,b],
        panes=[dict(axis=m,mark_type='Line' if m==a else 'Circle',detail='Month series',
              mark_style={'size':'0.78' if m==a else '0.51','mark-transparency':'255'},
              color='Line type',color_map={'Step':'#69B75E','Jump':'#4E79A7','Linear':'#999999'},tooltip=['ATTR(Named month)']) for m in (a,b)])
    for j in (0,1):
        e.configure_custom_tooltip(n,[dict(field='Category',bold=True),dict(text='   /   '),dict(field='ATTR(Named month)'),dict(text='\nSales:  $'),dict(field=[a,b][j],bold=True)],pane_index=j)
    clean(e,n,hide_gridlines=True,hide_zeroline=True,hide_table_dividers=False,table_dividers=[dict(scope='rows',line_visibility='on',line_pattern='solid',stroke_color='#C0C0C0',div_level='1'),dict(scope='cols',line_visibility='off')],label_formats=[dict(field=x,attr='text-format',value='*yyyy'),dict(field=a,attr='text-format',value='c$#,##0'),dict(field='Category',attr='vertical-align',value='center')],header_formats=[dict(field='Category',attr='width',value='94')],axis_style=dict(encodings=[{'field':x,'scope':'cols','major-origin':'#2014-01-01 00:00:00#','major-spacing':'1','major-units':'years','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':'#2013-10-20 00:00:00#','max':'#2018-02-14 00:00:00#'}]+[{'field':f,'scope':'rows','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':-1200,'max':51000,'major-origin':'0','major-spacing':'10000',**({'fold':'true','synchronized':'true'} if f==b else {})} for f in [a,b]],per_field=[dict(field=b,scope='rows',attr='display',value='false'),dict(field=a,scope='rows',attr='title',value='SALES'),dict(field=x,scope='cols',attr='title',value=' ')]))
    assemble(e,[text(' ',0,0,W,H,1),view(n,12,85,976,685),text('STEP, JUMP, OR LINEAR?',240,15,520,65,18,'#333333'),text('Chart Type',849,12,134,28,10),*buttons,text('#WORKOUTWEDNESDAY WEEK 17 2018',12,767,275,27,9),text('DESIGN BY: @ANNUJACKSON',767,767,221,27,9)])
    for mode in ('Step','Jump','Linear'):route(e,mode+' switch','Next','Style')


if __name__ == '__main__':
    build()
