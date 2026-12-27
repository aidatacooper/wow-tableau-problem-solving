"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
from datetime import date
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

def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)

def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH=1300,1000,'compare'
INPUT=0
REQUIRED_PARAMS=["Hover primary","Hover secondary"]

def prepare(hp,db,target):
    a=sql(db,'select "Sub-Category","Order Date","Sales" from @')
    b=Counter()
    for k,d,v in a:b[k,d.month]+=float(v)
    rows=[]
    for rank,k in enumerate(sorted({k for k,m in b},key=lambda c:sum(b[c,j] for j in range(1,13))),1):
        av=sum(b[k,j] for j in range(1,13))/12
        for j in range(1,13):rows.append((k,date(2018,j,1),b[k,j],av,str(rank)))
    write_model(hp,target,'Item:t|Month:d|Sales:n|Average:n|Order key:t',rows)

def render(e,info):
    free(e,'Hover primary');free(e,'Hover secondary')
    pal={'Primary':'#00C0C6','Secondary':'#F0007B','Muted':'#757575','Normal':'#959595'}
    dimension(e,'Highlight',"""IF [Item]=[Parameters].[Hover primary] THEN 'Primary' ELSEIF [Item]=[Parameters].[Hover secondary] THEN 'Secondary' ELSEIF [Parameters].[Hover primary]+[Parameters].[Hover secondary]='' THEN 'Normal' ELSE 'Muted' END""")
    e.set_datasource_color_palette('Highlight',pal)
    e.add_calculated_field('Guide',"IF [Highlight]='Primary' OR [Highlight]='Secondary' THEN [Average] END")
    e.add_calculated_field('Priority',"IF [Highlight]='Primary' OR [Highlight]='Secondary' THEN 10000000 ELSE -[Sales] END")
    dimension(e,'Position',"IF [Highlight]='Primary' OR [Highlight]='Secondary' THEN '0' ELSE [Order key] END")
    money(e,'Sales','Guide','Average')
    bg='#555555'
    for k,other in [('Top','secondary'),('Bottom','primary')]:
        f=keep(e,k+' items','[Item]<>[Parameters].[Hover '+other+']')
        chart(e,k,'Square',['Position'],label='Item',color='Highlight',color_map=pal,filters=f,tooltip=['MIN(Average)'])
        e.configure_custom_tooltip(k,[dict(field='Item',bold=True),dict(text=' average monthly sales was '),dict(field='MIN(Average)')])
        e.configure_custom_label(k,[dict(field='Item',fontcolor='#FFFFFF',fontsize=10,bold=True)])
        clean(e,k,background_color=bg,hide_axes=True,header_formats=[dict(field='Position',attr='color',value=bg),dict(field='Position',attr='font-size',value='1')],pane_mark_style={'size':'3','mark-labels-show':'true','mark-labels-cull':'false'})
    n='Monthly sales';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['EXACTDATE(Month)'],rows=['SUM(Sales)','MIN(Guide)'],panes=[dict(axis=a,mark_type='Line',detail='Item',color='Highlight',mark_style={'size':'1.1' if j==0 else '0.5'}) for j,a in enumerate(['SUM(Sales)','MIN(Guide)'])])
    e.configure_custom_tooltip(n,[dict(field='Item',bold=True),dict(text=' sales was '),dict(field='SUM(Sales)'),dict(text=' in '),dict(field='[Month]')],pane_index=0)
    e.configure_custom_tooltip(n,[dict(field='Item',bold=True),dict(text=' average monthly sales was '),dict(field='MIN(Guide)')],pane_index=1)
    clean(e,n,background_color=bg,hide_gridlines=True,header_formats=[dict(field='MIN(Guide)',attr='display',value='false')])
    assemble(e,[text('DYNAMIC HIGHLIGHT & COMPARE     /     Office supplies   •   2018',0,0,1300,58,18,'#FFFFFF',style={'background-color':'#555555'}),view('Top',12,65,1276,102),view(n,12,171,1276,693),view('Bottom',12,869,1276,104)])
    for k,t in [('Top','primary'),('Bottom','secondary')]:route(e,k,'Item','Hover '+t)


if __name__ == '__main__':
    build()
