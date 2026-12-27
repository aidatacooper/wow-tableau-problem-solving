"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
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
    e.configure_custom_tooltip(n,[dict(field='Chocolate',bold=True),dict(text='  •  '),dict(field='SUM(Share)'),dict(text=' of votes in '),dict(field='Brand')])
    clean(e,n,hide_gridlines=True)
    return n


W,H,DASH=800,600,'christmas'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    import csv
    raw=sql(db,'select * from @ order by 2,1 desc,3')
    products=[]
    csv.field_size_limit(5000000)
    with (ROOT/'inputs/retail-products.csv').open(encoding='utf8') as f:
        products=list(csv.DictReader(f))
    order=[q['brand'] for q in products]
    counts=Counter(brand for _,brand,_ in raw)
    rank=Counter()
    items=[]
    for vote,brand,name in raw:
        rank[brand]+=1
        j=rank[brand]
        status='Favourite' if j==1 else 'Last' if j==counts[brand] else 'Other'
        items.append((brand,name,str(j).zfill(2),vote,status,str(order.index(brand)+1)))
    write_model(hp,target,'Brand:t|Chocolate:t|Rank:t|Share:n|Standing:t|Display order:t',items)
    return products

MORE=['Published size']

def render(e,info):
    n='Chocolate favourites'
    e.set_field_format('Share','p0%')
    e.add_calculated_field('Left side','-0.55')
    a,b='SUM(Share)','MIN(Left side)'
    palette={'Favourite':'#F28E2B','Other':'#BAB0AC','Last':'#5C6068'}
    e.add_worksheet(n)
    e.add_calculated_field('Large label','IF SUM([Share])>0.11 THEN STR(INT(ROUND(SUM([Share])*100)))+"%" ELSE "" END',datatype='string',role='measure')
    e.add_calculated_field('Narrow label','IF SUM([Share])<=0.11 THEN STR(INT(ROUND(SUM([Share])*100)))+"%" ELSE "" END',datatype='string',role='measure')
    e.configure_layered_chart(n,columns=['Display order',a,b],rows=['Rank'],axis_shelf='cols',panes=[
        dict(axis=a,mark_type='Bar',detail='Chocolate',label=a,tooltip=['ATTR(Brand)','Large label','Narrow label'],color='Standing',color_map=palette,
            mark_style={'size':'1.485','mark-labels-cull':'false','mark-labels-show':'true','has-stroke':'false'}),
        dict(axis=b,mark_type='Bar',detail='Brand',label='Chocolate',mark_style={'mark-transparency':'0','mark-color':'#FFFFFF','mark-labels-cull':'false','mark-labels-show':'true','has-stroke':'false'})])
    e.configure_custom_label(n,[dict(field='Large label',bold=True,fontsize='8',fontcolor='#FFFFFF'),dict(field='Narrow label',bold=True,fontsize='7',fontcolor='#FFFFFF')],pane_index=0)
    scale={'encodings':[{'field':k,'scope':'cols','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':-.56,'max':.42,**({'fold':'true','synchronized':'true'} if k==b else {})} for k in [a,b]]}
    clean(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,disable_tooltip=True,axis_style=scale,
        label_formats=[dict(field=field,attr='display',value='false') for field in ['Rank','Display order']],
        panes_style=[dict(datalabel_style={'text-align':'center','vertical-align':'center','color-mode':'user','color':'#FFFFFF','font-size':'8','font-weight':'bold'}),
            dict(datalabel_style={'text-align':'left','vertical-align':'center','color-mode':'user','color':'#555555','font-size':'8','wrap':'on'})])
    def compose(w,d):
        def panel(kind,x,y,width,height,**attrs):
            return dict(type=kind,absolute=dict(x=round(x/w*100000),y=round(y/600*100000),w=round(width/w*100000),h=round(height/600*100000)),**attrs)
        gray='#777C84'
        zones=[panel('text',0,0,w,600,text=' ')]
        zones.append(panel('text',0,6,w,37,runs=[dict(text=s,font_name='Tableau Light' if k==gray else 'Tableau Book',font_alignment='1',font_size=16,font_color=k,bold=k!=gray) for s,k in [('UK ',gray),('favourite','#F28E2B'),(' vs ',gray),('least liked','#5C6068'),(' Christmas chocolates',gray)]]))
        zones.append(panel('text',0,37,w,32,runs=[dict(text='ranked for each brand',font_alignment='1',font_size=12,font_name='Tableau Light',font_color=gray)]))
        for j,q in enumerate(info):
            width=(w-24)/4
            zones.append(panel('bitmap',12+width*j,65,width,135,data_base64=q['photo_base64']))
        zones.append(panel('worksheet',12,204,w-24,343,name=n,fit='entire',show_title=False))
        for x,y,width,align,txt in [(8,549,280,'0','DATA: YouGov (goo.gl/Dxa3Vj)'),(w-280,547,272,'2','DESIGN BY: datanotes\nRE-CREATED BY: @EmmaWhyte')]:
            zones.append(panel('text',x,y,width,48,runs=[dict(text=txt,font_size=9,font_color=gray,font_alignment=align)]))
        e.add_dashboard(d,w,600,layout=dict(type='container',direction='floating',children=zones))
    compose(W,DASH)
    compose(1000,MORE[0])
    e.set_active_dashboard(DASH)


if __name__ == '__main__':
    build()
