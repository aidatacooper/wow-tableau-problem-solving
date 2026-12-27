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
def chart(e,n,kind,x=None,y=None,**kw):
    e.add_worksheet(n)
    e.configure_chart(n,mark_type=kind,columns=x or [],rows=y or [],**kw)
    e.configure_custom_label(n,[dict(field='ATTR(Product name)',fontsize=7),dict(text='\n'),dict(field='MIN(Margin)',bold=True,fontsize=9)])
    e.configure_custom_tooltip(n,[dict(field='ATTR(Product name)',bold=True),dict(text='\nProfit: $'),dict(field='SUM(Change)'),dict(text='   Profit ratio: '),dict(field='MIN(Margin)')])
    clean(e,n,hide_gridlines=True,pane_mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})
    return n


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH=500,800,'bridge'
INPUT=0
REQUIRED_PARAMS=["Region"]

def prepare(hp,db,target):
    rows=[]
    for r in ['All','Central','East','South','West']:
        a=sql(db,'select "Sub-Category",sum("Sales"),sum("Profit") from @'+('' if r=='All' else f""" where "Region"='{r}'""")+' group by 1 order by 2 desc')
        v=sum(x[1] for x in a);p=sum(x[2] for x in a)
        rows.append((r,'0 All',0.,p,p/v,'Positive'))
        y=0
        for j,(k,s,t) in enumerate(a[:5]+[('Other',sum(x[1] for x in a[5:]),sum(x[2] for x in a[5:]))],1):
            rows.append((r,str(j)+' '+k,y,t,t/s,'Positive' if t>=0 else 'Loss'));y+=t
    shapes=[]
    for r in rows:
        region,k,y,v,margin,tone=r
        j=int(k[0]);unit=next(x[3] for x in rows if x[0]==region and x[1]=='0 All')
        def rect(x0,x1,y0,y1,label,color):
            for i,(x,h) in enumerate([(x0,y0),(x0,y1),(x1,y1),(x1,y0)]):
                shapes.append((*r,float(x),float(h),None,label,str(i),color))
        rect(j-.36,j+.36,y,y+v,k,tone)
        shapes.append((*r,float(j),None,float(min(y,y+v)),k+' label','4',tone))
        if j<6:
            count=66 if j==0 else 4
            step=(5.28 if j==0 else .28)/count
            for p in range(count):
                x=j+.36+p*step
                rect(x,x+step*.57,y+v-unit*.001,y+v+unit*.001,k+' link '+str(p),'Link')
    write_model(hp,target,'Market:t|Group:t|Start:n|Change:n|Margin:n|Sign:t|X:n|Y:n|Label height:n|Tile:t|Corner:t|Paint:t',shapes)

def render(e,info):
    choose(e,'Region',['All','Central','East','South','West'])
    e.set_field_format('Margin','p0.0%');money(e,'Start','Change')
    dimension(e,'Product name',"MID([Group],3)")
    n='Contribution';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['MIN(X)'],rows=['MIN(Y)','MIN(Label height)'],filters=keep(e,'Visible','[Market]=[Parameters].[Region]'),panes=[
      dict(axis='MIN(Y)',mark_type='Polygon',path='Corner',detail='Tile',color='Paint',color_map={'Positive':'#ACBAC3','Loss':'#E48070','Link':'#7E8A91'},tooltip=['ATTR(Product name)','MIN(Change)','MIN(Margin)']),
      dict(axis='MIN(Label height)',mark_type='Text',detail='Tile',label='ATTR(Product name)',tooltip=['MIN(Change)','MIN(Margin)'],mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})])
    e.configure_custom_label(n,[dict(field='ATTR(Product name)',fontsize=7),dict(text='\n'),dict(field='MIN(Margin)',bold=True,fontsize=7)],pane_index=1)
    for j in [0,1]:e.configure_custom_tooltip(n,[dict(field='ATTR(Product name)',bold=True),dict(text='\nProfit: '),dict(field='MIN(Change)'),dict(text='   Profit ratio: '),dict(field='MIN(Margin)')],pane_index=j)
    clean(e,n,axis_style={'encodings':[dict(field='MIN(X)',scope='cols',range_type='fixed',min=-0.6,max=6.6,**{'class':'0'})]},hide_axes=True,hide_gridlines=True,hide_zeroline=True,background_color='#EDF1F3',pane_datalabel_style={'text-align':'center','vertical-align':'center'})
    assemble(e,[text('WEEK 48   PROFITABILITY BRIDGE',33,6,456,45,15),text('BARS SHOW TOP 5 SALES    |    COLORS HIGHLIGHT PROFIT RATIO',20,51,460,30,9),control('Region',148,86,204,62),view(n,5,156,490,594),text('#WorkoutWednesday    /    Week 48',60,753,398,36,10)])
if __name__=='__main__':build()
