"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from hashlib import sha256
from math import ceil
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


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH=800,800,'repeat'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    # The first input is the published Tableau Prep output. Keep all 781 rows for the shared filter.
    a=sql(db,'select * from @')
    rows=[(cid,x,y,d.to_date(),t.to_date(),p,q,r,s) for d,x,p,q,t,y,r,s,cid in a]
    write_model(hp,target,'Customer ID:t|First:n|Second:n|Initial:d|Next:d|Initial categories:i|Initial products:i|Repeat categories:i|Repeat products:i',rows)

def render(e,info):
    tint='#f1f8f8';blue='#4e79a7';pink='#d37295'
    x='SUM(First)';y='SUM(Second)'
    for k in ['First','Second']:e.set_field_format(k,'c"$"#,##0')
    e.add_calculated_field('Days apart',"DATEDIFF('day',[Initial],[Next])",datatype='integer',default_format='n#,##0')
    e.add_shared_filter('Customer ID',values=['BM-11140','SM-20320'],exclude=True)
    n='First and second';e.add_worksheet(n)
    metrics=['SUM(Days apart)','MIN(Initial)','MIN(Next)','SUM(Initial categories)','SUM(Initial products)','SUM(Repeat categories)','SUM(Repeat products)']
    e.configure_layered_chart(n,columns=[x],rows=[x,y],panes=[
        dict(axis=x,mark_type='Line',path='Customer ID',mark_style={'mark-color':'#898989','size':'0.72'}),
        dict(axis=y,mark_type='Circle',detail='Customer ID',tooltip=metrics,mark_style={'mark-color':'#499894','size':'0.96','mark-transparency':'129','has-stroke':'false'})])
    def axis(field,scope):
        return dict(field=field,scope=scope,**{'class':'0','field-type':'quantitative','range-type':'fixed','min':-500,'max':9000})
    axes=[axis(x,'cols'),axis(x,'rows'),dict(axis(y,'rows'),fold='true',synchronized='true')]
    clean(e,n,axis_style=dict(encodings=axes),hide_axes=True,hide_gridlines=True,hide_zeroline=True,hide_borders=True,background_color=tint)
    e.configure_custom_tooltip(n,[dict(text='')],pane_index=0)
    tip=[dict(field='Customer ID',bold=True),dict(text=' | '),dict(field='SUM(Days apart)',bold=True),dict(text=' days between purchases')]
    for name,color,date,amt,a,b in [('First',blue,'MIN(Initial)',x,metrics[3],metrics[4]),('Second',pink,'MIN(Next)',y,metrics[5],metrics[6])]:
        tip.extend([dict(text='\n'),dict(text='\n'),dict(text=name+' purchase on ',fontcolor='#666666'),dict(field=date,bold=True,fontcolor='#242424'),dict(text='\n'),
             dict(text='Sales: '),dict(field=amt,bold=True),dict(text=' | Categories: '),dict(field=a,bold=True),dict(text=' | Unique Products: '),dict(field=b,bold=True)])
    e.configure_custom_tooltip(n,tip,pane_index=1)
    for label,color,bounds in [('FIRST',blue,[4244,3846,6216,2564]),('SECOND',pink,[2228,5995,4120,4722])]:
        e.add_area_annotation(n,x,y,bounds,[dict(text='SPENT MORE ON ',fontsize=9),dict(text='\n'),dict(text=label,bold=True,fontcolor=color,fontsize=9),dict(text=' PURCHASE',fontsize=9)],background_color='#ffffffe6')
    for k,key,col,scope,alt in [('First',x,blue,'cols','rows'),('Second',y,pink,'rows','cols')]:
        e.add_worksheet(k)
        e.configure_chart(k,mark_type='GanttBar',columns=[key] if k=='First' else [],rows=[key] if k=='Second' else [],detail='Customer ID')
        attrs=[dict(field=key,scope=scope,attr='title',value='TOTAL SALES OF '+k.upper()+' PURCHASE')]
        clean(e,k,axis_style=dict(encodings=[axis(key,scope)],per_field=attrs),hide_gridlines=True,hide_zeroline=True,hide_borders=True,disable_tooltip=True,
              background_color=tint,pane_mark_style={'mark-color':col,'size':'1.24','mark-transparency':'129','has-stroke':'false'})
    headline=[dict(text=t,font_size=14,font_color=c,font_alignment='1',bold=(c!=basecolor)) for basecolor in ['#565656'] for t,c in [('DO CUSTOMERS SPEND MORE ON THEIR ',basecolor),('FIRST',blue),(' OR ',basecolor),('SECOND',pink),(' PURCHASE?',basecolor)]]
    assemble(e,[text(' ',0,0,W,H,1,style={'background-color':tint}),view(n,100,50,698,700),view('Second',20,50,110,700),view('First',100,722,698,78),
        box('text',0,3,W,46,runs=headline,style={'background-color':tint}),box('text',1,770,315,25,runs=[dict(text='#WORKOUTWEDNESDAY WEEK 24  |  BY ANN JACKSON',font_size=7,font_alignment='0',font_color='#535353')],style={'background-color':tint})])


if __name__ == '__main__':
    build()
