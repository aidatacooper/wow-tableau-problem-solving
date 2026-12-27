"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


def query(db, expression):
    return db.execute_list_query(expression.replace('@table', '"Extract"."Extract"'))


def parameter(e, name, values, default, kind='string'):
    e.add_parameter(name, datatype=kind, default_value=str(default), domain_type='list',
                    allowed_values=[str(v) for v in values])


def select(e, formula):
    e.add_calculated_field('Selection', 'IF ' + formula + ' THEN "Keep" ELSE "Skip" END',
                           datatype='string', role='dimension')
    return [dict(column='Selection', values=['Keep'])]


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 63, parameter=name, mode='compact')


def clean(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
        hide_gridlines=True, hide_zeroline=True, hide_table_dividers=True, **style)


def fix(x, y):
    return {'x': {'min': str(x[0]), 'max': str(x[1])}, 'y': {'min': str(y[0]), 'max': str(y[1])}}


def string(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


W,H,DASH=550,1200,'Total products by sub-category'
COLORS={'2014':'#409339','2015':'#72cf67','2016':'#f7cb00','2017':'#f87700'}
ICONS=dict(zip('Paper Binders Phones Furnishings Art Accessories Storage Appliances Chairs Labels Machines Tables Bookcases Envelopes Supplies Fasteners Copiers'.split(),'📝📒📞📻🎨📫📦💻💺🔖⏰🔷📚✉✂📌🖨'))


def model(hp,db,target):
    products=defaultdict(list)
    for sub,item,d in query(db,'SELECT "Sub-Category","Product Name",MIN("Order Date") FROM @table GROUP BY 1,2 ORDER BY 3,2'):
        products[sub].append((item,d))
    rows=[]
    for idx,sub in enumerate(sorted(products,key=lambda s:(-len(products[s]),s))):
        n=len(products[sub])
        for rank,(item,d) in enumerate(products[sub]):
            y=120-(idx//5)*40
            title=sub+' '+ICONS.get(sub,'')+'\n'+str(n)+' products'
            rows.append((sub,item,date(d.year,d.month,d.day),str(d.year),14*(idx%5)+rank%10,y+rank//10,
                        y+(n-1)//10+6 if rank==5 else None,title if rank==5 else None))
    extract(hp,target,[('Sub-Category','s'),('Product','s'),('Introduction','d'),('Year','s'),('Column','i'),
        ('Position','i'),('Above','i'),('Heading','s')],rows)


def render(e):
    for f,expr in [('Panel column','STR(INT([Column]/14)+1)'),('Panel row','STR(4-INT([Position]/40))')]:
        e.add_calculated_field(f,expr,datatype='string',role='dimension')
    for f,expr in [('Dot','[Column]%14'),('Height','[Position]%40'),('Caption','[Above]%40')]:
        e.add_calculated_field(f,expr)
    e.add_worksheet('Products')
    e.configure_layered_chart('Products',columns=['Panel column','MIN(Dot)'],rows=['Panel row','MIN(Height)','MIN(Caption)'],hide_axes=True,
        panes=[dict(axis='MIN(Height)',mark_type='Circle',color='Year',color_map=COLORS,detail='Product',tooltip=['MIN(Introduction)','Sub-Category'],
                    mark_style={'size':'0.37'}),
               dict(axis='MIN(Caption)',mark_type='Text',label='Heading',mark_style={'mark-color':'#414141','mark-labels-show':'true'})])
    e.configure_custom_tooltip('Products',[dict(field='Product',bold=True),dict(text='\n'),dict(field='MIN(Introduction)')],pane_index=0)
    clean(e,'Products',hide_axes=True,header_formats=[dict(field=f,attr='color',value='#ffffff') for f in ['Panel column','Panel row']]+[dict(field='Panel row',attr='width',value='1'),dict(field='Panel column',attr='height',value='1')],axis_style={'encodings':[
        dict(field='MIN(Dot)',scope='cols',range_type='fixed',min=-3,max=12),
        dict(field='MIN(Height)',scope='rows',range_type='fixed',min=-1,max=40),
        dict(field='MIN(Caption)',scope='rows',range_type='fixed',min=-1,max=40,synchronized='true',fold='true')]},
        pane_datalabel_style={'text-align':'center','vertical-align':'center','font-size':'9'})
    layout=dict(type='container',direction='vertical',children=[
      dict(type='text',text='TOTAL PRODUCTS BY SUB-CATEGORY',font_size=16,fixed_size=46),
      dict(type='text',text='1 dot = 1 product    /    Year of introduction',font_size=10,fixed_size=36),
      dict(type='container',direction='horizontal',fixed_size=40,children=[dict(type='text',text='● '+k,font_color=c,font_size=11) for k,c in COLORS.items()]),
      dict(type='worksheet',name='Products',show_title=False,fit='entire'),
      dict(type='text',text='WORKOUT WEDNESDAY   /   WEEK 15    •    LUKE STANKE',font_size=10,fixed_size=44)])
    e.add_dashboard(DASH,W,H,layout=layout)
    e.set_active_dashboard(DASH)

if __name__ == '__main__':
    build()
