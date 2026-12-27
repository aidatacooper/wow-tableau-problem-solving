"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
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


W,H,DASH=1000,800,'city weather'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    a=sql(db,'select * from @')
    write_model(hp,target,'City:t|Month number:i|Temperature:i',[(c,d.month,v) for c,d,v in a])
    return sorted(set(c for c,d,v in a))

def render(e,info):
    e.add_shared_filter('City',all_members=True)
    f=[]
    calc=e.add_calculated_field
    calc('Current month','MONTH(TODAY())')
    calc('Now','IF [Month number]=[Current month] THEN [Temperature] END')
    calc('Highest','{ EXCLUDE [City] : MAX([Now]) }')
    calc('Hottest','IF [Now]=[Highest] THEN [Now] END')
    for k in ['Temperature','Now','Hottest']:e.set_field_format(k,'n0"°"')
    dimension(e,'Month key','RIGHT("0"+STR([Month number]),2)')
    colors={'Warrington':'#007DEE','Minneapolis':'#00A2AC','Salt Lake City':'#FF4193','Phoenix':'#FF8335'}
    colors['Phoenix']='#FF6E34';colors['Salt Lake City']='#FA4F99'
    for c,col in zip([c for c in info if c not in ('Phoenix','Salt Lake City')],['#37BFC4','#439DF3']):colors[c]=col
    e.set_datasource_color_palette('City',colors)
    dimension(e,'Slot',"CASE [City] WHEN 'Phoenix' THEN '01' WHEN 'Warrington' THEN '02' WHEN 'Salt Lake City' THEN '03' ELSE '04' END")
    chart(e,'Legend','Text',['Slot'],label='City',color='City',filters=f,color_map=colors)
    clean(e,'Legend',hide_axes=True,disable_tooltip=True,header_formats=[dict(field='Slot',attr='display',value='false'),dict(field='Slot',attr='color',value='#FFFFFF')])
    calc('Month date','MAKEDATE(2000,[Month number],1)',datatype='date',role='dimension')
    calc('Calendar marker','MAKEDATE(2000,[Current month],1)',datatype='date',role='dimension')
    calc('Fahrenheit','120')
    e.set_field_format('Month date','*mmm')
    n='High temperatures';e.add_worksheet(n)
    x='EXACTDATE(Month date)';y='MIN(Temperature)';z='MIN(Now)'
    e.configure_layered_chart(n,columns=[x],rows=[y,z],filters=f,panes=[dict(axis=y,mark_type='Line',color='City',tooltip=['MIN(Calendar marker)','MIN(Fahrenheit)'],mark_style={'size':'0.84'}),dict(axis=z,mark_type='Circle',color='City',label='MIN(Hottest)',mark_style={'size':'1.1','mark-labels-show':'true','mark-labels-cull':'false'})])
    e.configure_custom_label(n,[dict(field='MIN(Hottest)',bold=True,fontsize=10,fontcolor='#333333')],pane_index=1)
    ref=e.add_reference_line(n,axis_field=x,value_field='MIN(Calendar marker)',formula='min',scope='per-table',label_type='none')
    e.configure_reference_line_style(n,ref.split("'")[1],{'stroke-color':'#BBBBBB','stroke-size':'1','line-pattern-only':'dotted'})
    ref=e.add_reference_line(n,axis_field=y,value_field='MIN(Fahrenheit)',formula='min',scope='per-table',label_type='custom',label='in Fahrenheit')
    e.configure_reference_line_style(n,ref.split("'")[1],{'stroke-color':'#DDDDDD','stroke-size':'1'})
    axes={'per_field':[dict(field=x,scope='cols',attr='title',value=''),dict(field=y,scope='rows',attr='title',value='')],'encodings':[{'field':x,'scope':'cols','major-origin':'#2000-01-01#','major-spacing':'2','major-units':'months','type':'space','attr':'space','class':'0','field-type':'quantitative'}]+[{'field':field,'scope':'rows','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':0,'max':125,'major-origin':'0','major-spacing':'20',**({'fold':'true','synchronized':'true'} if field==z else {})} for field in [y,z]]}
    clean(e,n,axis_style=axes,panes_style=[{},dict(datalabel_style={'text-align':'center','vertical-align':'top','font-size':'10','font-weight':'bold'})],label_formats=[dict(field=x,attr='text-format',value='*mmm')],hide_gridlines=False,hide_zeroline=True,disable_tooltip=True,header_formats=[dict(field=z,attr='display',value='false')],hide_axes=False)
    column=dict(type='container',direction='vertical',style={'padding-'+k:'150' for k in ['left','right','top','bottom']},absolute=dict(x=0,y=0,w=100000,h=100000),children=[dict(type='text',text='Average high temperatures in',font_size=17,fixed_size=36,font_color='#666666'),dict(type='worksheet',name='Legend',show_title=False,fit='entire',fixed_size=40),dict(type='worksheet',name=n,show_title=False,fit='entire')])
    control=dict(type='filter',field='City',worksheet=n,mode='checkdropdown',show_all=True,absolute=dict(x=85200,y=20500,w=14200,h=7000))
    control_box=dict(type='container',direction='vertical',absolute=dict(x=85100,y=17700,w=14400,h=7500),children=[control])
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='floating',children=[column,control_box]))
    e.set_active_dashboard(DASH)
if __name__=='__main__':build()
