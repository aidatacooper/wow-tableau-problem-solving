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


def dimension(e, name, expression):
    e.add_calculated_field(name, expression, datatype='string', role='dimension')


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


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH=1200,650,'discount'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    from collections import defaultdict
    from math import floor
    raw=sql(db,'select "Sub-Category","Product Name",sum("Quantity"),sum("Sales"),avg("Discount") from @ group by 1,2 order by 1,2')
    samples=defaultdict(list)
    for family,product,qty,_,_ in raw:samples[family].append(qty)
    import random
    rng=random.Random(20)
    for arr in samples.values():
        arr[:]=[(k+.5)/len(arr) for k in range(len(arr))]
        rng.shuffle(arr)
    rows=[]
    for j,(family,product,qty,sales,discount) in enumerate(raw):
        rows.append((family,product,qty,str(qty),float(sales)/qty,floor(float(discount)/.05)/20,float(discount),samples[family].pop(),1))
    write_model(hp,target,'Furniture:t|Product:t|Quantity:n|Bin:t|Price:n|Discount bin:n|Discount:n|Jitter:n|Count products:i',rows)
def render(e,info):
    e.add_set('Quantities','Bin',members=[])
    e.add_calculated_field('Count chosen','{ FIXED : MAX(IF [Quantities] THEN 1 ELSE 0 END) }')
    e.add_calculated_field('Count selected',"IF [Count chosen]=0 OR [Quantities] THEN 1 ELSE 0 END")
    e.add_calculated_field('Per product','[Quantity]',default_format='n0')
    e.set_field_format('Price','c"$"#,##0.00')
    e.set_field_format('Discount bin','p0%')
    e.set_field_format('Quantity','n0')
    e.set_field_format('Discount','p0.0%')
    n='Quantity distribution';u='Unit price';d='Discount'
    fill=['#FF007F','#17BECF','#F28E2B']
    def bands(level):
        return [dict(scope='rows',attr=k,value=v) for k,v in [('band-color','#F6F6F6'),('band-size','1'),('band-level',str(level))]]
    def space(field,scope,minimum,maximum,major,**rest):
        return {'field':field,'scope':scope,'min':minimum,'max':maximum,'major-origin':'0','major-spacing':str(major),'class':'0','attr':'space','field-type':'quantitative','type':'space','range-type':'fixed',**rest}
    def title(field,scope,s):
        return dict(field=field,scope=scope,attr='title',value=s)
    def hide(field,scope):
        return dict(field=field,scope=scope,attr='display',value='false')
    x,b,y='MIN(Quantity)','MIN(Per product)','SUM(Count products)'
    e.add_worksheet(n)
    e.configure_layered_chart(n,columns=[x,b],rows=['Furniture',y],axis_shelf='cols',panes=[
        dict(axis=x,mark_type='Bar',detail='Bin',mark_style={'size':'0.585','mark-color':fill[0],'mark-transparency':'155','has-stroke':'false'}),
        dict(axis=b,mark_type='Circle',detail='Product',mark_style={'size':'0.01','mark-transparency':'0','has-stroke':'false'})])
    e.configure_custom_tooltip(n,[dict(field='Furniture',bold=True),dict(text='\nNumber of products:\t'),dict(field=y),dict(text='\nQuantity sold:\t'),dict(field=x)])
    line=e.add_reference_line(n,axis_field=b,value_field=b,scope='per-cell',boxplot=True,pane_index=0)
    e.configure_reference_line_style(n,line.split("'")[1],{'palette':'bp_gray30','fill-color':'#F0F0F0D9','opacity':'52','whisker-end':'small','whisker-stroke-color':'#555555','whisker-stroke-size':'1'})
    ax={'encodings':[space(x,'cols',-2.64,78.6,10),space(b,'cols',-2.64,78.6,10,fold='true',synchronized='true'),space(y,'rows',0,19,5)],
        'per_field':[title(x,'cols','QUANTITY SOLD'),title(y,'rows',''),hide(b,'cols')]}
    clean(e,n,hide_gridlines=True,hide_zeroline=True,axis_style=ax,table_formats=bands(1),header_formats=[dict(field='Furniture',attr='width',value='104')],label_formats=[dict(field='Furniture',attr='text-align',value='center')])
    price='MIN(Price)';jit='MIN(Jitter)'
    e.add_worksheet(u)
    e.configure_chart(u,'Circle',columns=[price],rows=['Furniture',jit],label='Product',detail='Bin',tooltip=['MIN(Quantity)','MIN(Discount)'])
    e.configure_custom_tooltip(u,[dict(field='Product',bold=True),dict(text='\nAverage Unit Price:\t'),dict(field=price)])
    line=e.add_reference_line(u,axis_field=price,value_field=price,scope='per-pane',formula='average',label_type='none')
    e.configure_reference_line_style(u,line.split("'")[1],{'line-visibility':'on','line-pattern-only':'dotted','stroke-size':'1','stroke-color':'#979797'})
    clean(e,u,hide_gridlines=True,hide_zeroline=True,table_formats=bands(0),label_formats=[dict(field='Furniture',attr='display',value='false')],axis_style={
        'encodings':[space(price,'cols',-317,705,500),space(jit,'rows',-.077,1.077,1)],'per_field':[title(price,'cols','AVG UNIT PRICE'),hide(jit,'rows')]},
        pane_mark_style={'mark-transparency':'155','size':'1','has-stroke':'false','mark-color':fill[1],'mark-labels-show':'true','mark-labels-mode':'highlight','mark-labels-cull':'true'})
    e.configure_worksheet_style(u,panes_style=[dict(datalabel_style={'font-size':'7','color':'#333333'})])
    dx='SUM(Count selected)';dy='Average discount'
    e.add_calculated_field(dy,'[Discount bin]',datatype='real',role='dimension',field_type='quantitative',default_format='p0%')
    dimension(e,'Discount key',"STR(INT(ROUND([Discount bin]*100)))")
    e.add_worksheet(d)
    e.configure_chart(d,'Bar',columns=[dx],rows=['Furniture',dy],detail='Discount key')
    e.configure_custom_tooltip(d,[dict(field='Furniture',bold=True),dict(text='\nNumber of products: '),dict(field=dx),dict(text='\nAverage discount bin:\t'),dict(field=dy)])
    clean(e,d,hide_gridlines=True,hide_zeroline=True,table_formats=bands(0),label_formats=[dict(field='Furniture',attr='display',value='false')],
        axis_style={'encodings':[space(dy,'rows',-.075,1.075,.5,reverse='true')],'per_field':[title(dx,'cols','# PRODUCTS'),title(dy,'rows','DISCOUNT')]},
        pane_mark_style={'mark-color':fill[2],'mark-transparency':'155','size':'1','has-stroke':'true','stroke-color':'#FFFFFF'})
    def tile(k,w):
        return dict(type='worksheet',name=k,fit='entire',show_title=False,fixed_size=w,style={'padding-top':'0','padding-bottom':'0','padding-left':'0','padding-right':'0'})
    def heading(s,w,align='0'):
        return dict(type='text',fixed_size=w,runs=[dict(text=s,font_color='#355077',font_size=9,font_alignment=align)])
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',style={'padding-left':'8','padding-right':'8','padding-top':'7','padding-bottom':'4'},children=[
        dict(type='text',fixed_size=52,runs=[dict(text='ALL ABOUT DISTRIBUTIONS IN FURNITURE',font_color='#606060',font_size=16,bold=True,font_alignment='1')]),
        dict(type='container',direction='horizontal',fixed_size=36,children=[heading('HOW MANY PRODUCTS SOLD X QUANTITY?',703),heading('WHAT WAS THEIR UNIT PRICE?',252,'1'),heading('HOW WERE THEY DISCOUNTED?',225,'1')]),
        dict(type='container',direction='horizontal',children=[tile(n,703),tile(u,252),tile(d,229)]),
        dict(type='text',fixed_size=36,runs=[dict(text='#WORKOUTWEDNESDAY WEEK 20 2018 | WORKOUT BY: ',font_color='#555555',font_size=8,font_alignment='2'),dict(text='@ANNUJACKSON',font_size=8,font_color='#FF007F',font_alignment='2')])]))
    e.set_active_dashboard(DASH)
    e.add_dashboard_set_action(DASH,n,'Quantities',event_type='on-select',caption='Select quantities',clear_option='exclude-all',single_select=False,selection_mode='assign')

    e.add_dashboard_action(DASH,'highlight',source_sheet=n,target_sheets=[n,u],fields=['Bin'],caption='Matching quantities')

if __name__=='__main__':build()
