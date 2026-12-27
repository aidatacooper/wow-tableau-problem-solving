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


W,H,DASH=375,667,'order progress'
INPUT=0
REQUIRED_PARAMS=["Display"]

def prepare(hp,db,target):
    a=sql(db,'select "Sub-Category",count(distinct "Order ID") from @ group by 1 order by 2 desc')
    t=sql(db,'select count(distinct "Order ID") from @')[0][0]
    rows=[]
    for k,v in a:
        for part,point in [('Shadow','0'),('Shadow','1'),('Progress','0'),('Progress','1'),('Name','2'),('Value','3')]:
            rows.append((k,v,v/t,v/a[0][1],1.,part,point))
    write_model(hp,target,'Item:t|Orders:i|Portion:n|Relative:n|Full:n|Part:t|Point:t',rows)

def render(e,info):
    choose(e,'Display',['Percent of orders','Orders'])
    e.add_calculated_field('Progress',"IF [Parameters].[Display]='Orders' THEN [Relative] ELSE [Portion] END")
    dimension(e,'Reading',"IF [Part]='Name' THEN [Item] ELSEIF [Part]='Value' THEN (IF [Parameters].[Display]='Orders' THEN STR([Orders]) ELSE STR(ROUND(100*[Portion],1))+'%' END) ELSE '' END")
    e.add_calculated_field('Along',"IF [Point]='0' THEN 0.0 ELSEIF [Point]='2' THEN 0.16 ELSEIF [Point]='3' THEN 1.13 ELSEIF [Part]='Progress' THEN [Progress] ELSE 1.0 END")
    e.add_calculated_field('Bar y',"IF INT([Point])<2 THEN 0.24 END")
    e.add_calculated_field('Text y',"IF [Part]='Name' THEN 0.68 ELSEIF [Part]='Value' THEN 0.28 END")
    e.set_field_format('Portion','p0.0%')
    n='Order frequency';e.add_worksheet(n)
    tt=['MIN(Orders)','MIN(Portion)']
    e.configure_layered_chart(n,columns=['MIN(Along)'],rows=['Item','MIN(Bar y)','MIN(Text y)'],hide_axes=True,sort_descending='SUM(Orders)',sort_field='Item',panes=[
        dict(axis='MIN(Bar y)',mark_type='Line',path='Point',color='Part',color_map={'Shadow':'#181818','Progress':'#F28E2B','Name':'#222222','Value':'#222222'},tooltip=tt,mark_style={'size':'1.45'}),
        dict(axis='MIN(Text y)',mark_type='Text',label='Reading',tooltip=tt,mark_style={'mark-color':'#FFFFFF','mark-labels-show':'true','mark-labels-cull':'false'})])
    e.configure_custom_label(n,[dict(field='Reading',fontsize=9,fontcolor='#FFFFFF')],pane_index=1)
    for j in range(2):e.configure_custom_tooltip(n,[dict(field='Item',bold=True),dict(text='\nOrders: '),dict(field='MIN(Orders)'),dict(text='\nPercent of Total Orders: '),dict(field='MIN(Portion)')],pane_index=j)
    clean(e,n,background_color='#222222',hide_axes=True,hide_gridlines=True,hide_zeroline=True,header_formats=[dict(field='Item',attr='width',value='1'),dict(field='Item',attr='color',value='#222222')],axis_style={'encodings':[dict(field=f,scope=scope,range_type='fixed',min=0,max=m,**{'class':'0'},**flags) for f,scope,m,flags in [('MIN(Along)','cols',1.26,{}),('MIN(Bar y)','rows',1,{}),('MIN(Text y)','rows',1,dict(synchronized='true',fold='true'))]]})
    assemble(e,[text('What sub-categories are ordered most?',0,0,375,42,12,'#ffffff',style={'background-color':'#222222'}),box('paramctrl',0,42,375,62,parameter='Display',mode='list',style={'background-color':'#222222','color':'#FFFFFF'}),view(n,0,104,375,563)])
if __name__=='__main__':build()
