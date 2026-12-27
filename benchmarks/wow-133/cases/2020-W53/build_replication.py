"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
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
        editor.set_hyper_connection(str(model_path))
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


W,H,DASH = 1200,800,'Executive sales'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    import csv,base64
    rows=[(s,date(d.year,1+3*((d.month-1)//3),1),float(v),float(p),int(q),float(a),str(d.year)+' Q'+str((d.month-1)//3+1))
          for s,d,v,p,q,a in sql(db,'select "Segment","Order Date","Sales","Profit","Quantity","Discount" from @')]
    write_model(hp,target,'Segment:t|Quarter:d|Sales:n|Profit:n|Units:i|Discount:n|Period:t',rows)
    with (ROOT/'inputs/article-media.csv').open(encoding='utf-8') as stream:
        asset,=csv.DictReader(stream)
    assert sha256(base64.b64decode(asset['png'])).hexdigest()==asset['sha256']
    return asset['png']


def render(e,info):
    gray='#666666';white='#ffffff';back='#f5f5f5'
    def stack(children,way='vertical',h=None,style=None):
        return dict(type='container',direction=way,children=children,style=style or {},**({'fixed_size':h} if h else {}))
    def words(t,h,size,color,align='1',bold=True,**over):
        return dict(type='text',**({'fixed_size':h} if h else {}),runs=[dict(text=t,font_color=color,font_size=size,font_name='Tableau Bold' if bold else 'Tableau Book',bold=bold,font_alignment=align)],
                    style={'margin':'4',**over})
    def line(c,h,g=0):return dict(type='empty',fixed_size=h,style={'background-color':c,'margin-left':str(g),'margin-right':str(g)})
    def tile(n,h=None):
        return dict(type='worksheet',name=n,show_title=False,fit='entire',style={'margin':'4'},**({'fixed_size':h} if h else {}))
    card=dict(background_color=white,border_style='solid',border_color='#d4d4d4',border_width='1',margin='10',padding='10')
    def kpi(n,measure,title,col,filters=None,height=None):
        chart(e,n,'Text',label=measure,filters=filters)
        e.configure_custom_label(n,[dict(field=measure,fontsize=24,bold=True,fontname='Tableau Bold',fontcolor=col),
            dict(text='\n'),dict(text=title,fontsize=9,fontcolor=gray)])
        clean(e,n,hide_axes=True,disable_tooltip=True,pane_cell_style={'text-align':'center','vertical-align':'center'})
        return tile(n,height)
    e.set_field_format('Discount','p0.0%');e.set_field_format('Units','n#,##0')
    for n in ['Sales','Profit']:e.set_field_format(n,'c"$"#,##0')
    e.add_calculated_field('Segment volume','[Sales]')
    e.set_field_format('Segment volume','c"$"#,##0,K')
    e.add_calculated_field('Volume edge','[Sales]')
    e.set_field_format('Volume edge','c"$"#,##0,K')
    e.set_field_format('Quarter','*yyyy "Q"q')
    kpis=[kpi(title,measure,title,gray) for title,measure in zip(['SALES','PROFIT','QUANTITY','AVG. DISCOUNT'],['SUM(Sales)','SUM(Profit)','SUM(Units)','AVG(Discount)'])]
    cards=[]
    for segment,col in zip(['Consumer','Corporate','Home Office'],['#6cc2bd','#5a809e','#7c79a2']):
        f=[dict(column='Segment',values=[segment])]
        title=segment+' sales';n=segment+' quarters'
        x='EXACTDATE(Quarter)';y='SUM(Segment volume)';z='SUM(Volume edge)'
        e.add_worksheet(n)
        e.configure_layered_chart(n,columns=[x],rows=[y,z],filters=f,panes=[
            dict(axis=z if kind=='Line' else y,mark_type=kind,tooltip=['ATTR(Period)'],mark_style={'mark-color':col,'size':'1.0','mark-transparency':'153' if kind=='Area' else '255'})
            for kind in ['Area','Line']])
        clean(e,n,hide_gridlines=False,hide_zeroline=True,hide_band_color=True,hide_borders=True,
            axis_style={'per_field':[dict(field=z,scope='rows',attr='display',value='false'),dict(field=y,scope='rows',attr='title',value=''),dict(field=x,scope='cols',attr='title',value='')],
            'encodings':[{'class':'0','field':y,'scope':'rows','type':'space','min':0,'max':126500,'range-type':'fixed','major-spacing':'50000','major-origin':'0'},
                         {'class':'0','field':x,'scope':'cols','type':'space','major-spacing':'1','major-units':'years','major-origin':'#2017-10-01#'}]},
            label_formats=[dict(field=x,attr='text-format',value='*yyyy "Q"q'),dict(field=x,attr='font-size',value='9'),dict(field=y,attr='font-size',value='9')])
        for j in (0,1):
            e.configure_custom_tooltip(n,[dict(field='ATTR(Period)',fontsize=14,bold=True,fontcolor='#111e29'),dict(text='\n'),dict(text='\n'),dict(field=z if j else y,fontcolor='#111e29')],pane_index=j,show_buttons=False)
        cards.append(stack([words(segment.upper(),62,20,col),line(col+'b4',3,10),kpi(title,'SUM(Sales)','SALES',col,f,152),line('#d4d4d4',2,30),tile(n)],style=card))
    logo=dict(type='bitmap',data_base64=info,fixed_size=120,style=dict(margin='5'))
    head=stack([logo,words('EXECUTIVE SALES',None,28,gray,'0',**{'margin-left':'30'})],'horizontal',75,dict(background_color=white))
    foot=words('CHALLENGE BY BRAD WERNER   |   #WOW2020 WEEK 53   |   SUPERSTORE',17,9,gray,bold=False)
    e.add_dashboard(DASH,W,H,layout=stack([head,line('#f57d7c',5),stack(kpis,'horizontal',105,card),stack(cards,'horizontal'),foot],style=dict(background_color=back)))
    e.set_active_dashboard(DASH)


if __name__ == '__main__':
    build()
