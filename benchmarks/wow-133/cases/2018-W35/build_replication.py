"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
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


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]

def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH=1000,1300,'profit panels'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    g=defaultdict(lambda:[0.,0.])
    for s,r,c,k,v,p in sql(db,'select "State","Region","Category","Sub-Category","Sales","Profit" from @'):
        for st,rg in [(s,r),('US','National')]:
            b=g[st,rg,'Phones' if k=='Phones' else 'Other tech' if c=='Technology' else c];b[0]+=v;b[1]+=p
    rows=[]
    for j,(s,r) in enumerate(sorted(set((s,r) for s,r,c in g),key=lambda x:(x[0]=='US',x[0]))):
        z=[(c,v,p) for (k,t,c),(v,p) in g.items() if k==s]
        for c,v,p in z:
            margin=max(0.,p/v);d=margin**.5
            left=-1 if c in ['Office Supplies','Furniture'] else 1
            top=1 if c in ['Office Supplies','Other tech'] else -1
            col=0 if s=='US' else j%7;row=0 if s=='US' else -(j//7)
            winner=r if p==max(u for _,w,u in z) else 'Other'
            for key,(dx,dy) in enumerate([(0,0),(1,0),(1,1),(0,1)]):
                rows.append((s,r,c,p,v,margin,winner,str(key),s+' / '+c,1.7*col+left*(d*dx+.012),1.9*row+top*(d*dy+.012),None))
            if margin>=.012:rows.append((s,r,c,p,v,margin,winner,'5',s+' / '+c+' label',1.7*col+left*(.5*d+.012),None,1.9*row+top*(.5*d+.012)))
        for label,w,h in [('Horizontal',.68,.006),('Vertical',.006,.68)]:
            for vtx,(xx,yy) in enumerate([(-w,-h),(w,-h),(w,h),(-w,h)]):
                rows.append((s,r,label,0.,0.,0.,'Axis',str(vtx+6),s+label,1.7*col+xx,1.9*row+yy,None))
        rows.append((s,r,'Name',0.,0.,0.,'Other','0',s,1.7*col,None,1.9*row+.76))
    write_model(hp,target,'State:t|Region:t|Category:t|Profit:n|Sales:n|Margin:n|Winner:t|Vertex:t|Cell:t|X:n|Y:n|Title y:n',rows)

def render(e,info):
    dimension(e,'Caption',"IF [Category]='Name' THEN [State] ELSEIF [Vertex]='5' AND [Margin]>=0.012 THEN STR(INT(ROUND(100*[Margin])))+'%' END")
    money(e,'Profit','Sales');e.set_field_format('Margin','p0.0%')
    for n,key in [('States','<>'),('Country','=')]:
        f=keep(e,n+' only',"[State]"+key+"'US'")
        e.add_worksheet(n)
        p={'Axis':'#A0A0A0','Other':'#D5D6D6','South':'#F4D56D','Central':'#47A567','West':'#58A7B2','East':'#DA6A66','National':'#F3D154'}
        e.configure_layered_chart(n,columns=['MIN(X)'],rows=['MIN(Y)','MIN(Title y)'],filters=f,panes=[dict(axis='MIN(Y)',mark_type='Polygon',path='Vertex',detail='Cell',color='Winner',color_map=p,tooltip=['MIN(Profit)','MIN(Sales)','MIN(Margin)','ATTR(State)','ATTR(Category)']),dict(axis='MIN(Title y)',mark_type='Text',label='Caption',detail='Cell',mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})])
        e.configure_custom_tooltip(n,[dict(field='ATTR(State)',bold=True),dict(text='  /  '),dict(field='ATTR(Category)'),dict(text='\nSales: '),dict(field='MIN(Sales)'),dict(text='   Profit: '),dict(field='MIN(Profit)'),dict(text='\nDisplayed margin: '),dict(field='MIN(Margin)')],pane_index=0)
        e.configure_custom_tooltip(n,[dict(field='Cell'),dict(text='  '),dict(field='Caption')],pane_index=1)
        high=0.94;low=-12.28 if n=='States' else -.79
        axes=[{'field':k,'scope':s,'type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':l,'max':u} for k,s,l,u in [('MIN(X)','cols',-.85,11.05 if n=='States' else .85),('MIN(Y)','rows',low,high),('MIN(Title y)','rows',low,high)]]
        axes[-1].update(fold='true',synchronized='true')
        clean(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,axis_style={'encodings':axes})
    assemble(e,header('Superstore profit ratio by category','Top    Office supplies   |   Other tech       •       Bottom    Furniture   |   Phones',615)+[text('Square area shows margin. Highest profit in each state takes its region color.',15,90,620,58,11),view('Country',655,9,329,147),view('States',15,171,970,1109)])


if __name__ == '__main__':
    build()
