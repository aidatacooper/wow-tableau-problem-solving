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
                info = model(hp, db, target)
        editor = connect(target)
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'


def select(e, name, options, default):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=options)


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


W, H, DASH = 850, 700, 'Product reach by region'
COLORS = ['#4f81bc','#fc9120','#4caa48','#ba79a9']
PALE = ['#b2d5f2','#ffcb94','#a9db99','#dbb5d2']


def model(hp, db, target):
    from collections import Counter
    areas = defaultdict(set)
    for product, region in db.execute_list_query(f'SELECT "Product Name","Region" FROM {TABLE}'):
        areas[product].add(region)
    records = [(product, str(len(regions)), ', '.join(sorted(regions)), 1)
               for product, regions in sorted(areas.items())]
    tiles=[]
    for reach,ratio in enumerate([1.6,1.3,2.65,2.65],1):
        items=[r for r in records if r[1]==str(reach)]
        num=len(items);lines=max(1,round((num/ratio)**.5));offset=0
        for j in range(lines):
            end=round(num*(j+1)/lines);width=end-offset
            for idx,r in enumerate(items[offset:end]):
                for vertex,(a,b) in enumerate([(0,0),(1,0),(1,1),(0,1)]):
                    tiles.append((*r,(idx+a)/width,(offset+b*width)/num,str(vertex)))
            offset=end
    extract(hp, target, [('Product','s'),('Reach','s'),('Regions','s'),('Weight','i'),('X','n'),('Y','n'),('Vertex','s')], tiles)
    render.products=records
    return Counter(len(r) for r in areas.values())


def render(e, counts):
    total = sum(counts.values())
    side = round(822*(counts[1]+counts[2])/total)
    top = round(495*counts[4]/(counts[4]+counts[3]))
    cut = round(495*counts[2]/(counts[1]+counts[2]))
    x = 14+822-side
    boxes = [(x,139+cut,side,495-cut), (x,139,side,cut),
             (14,139+top,822-side,495-top), (14,139,822-side,top)]
    zones = [text('How many regions do products sell in?',8,6,404,48,14)]
    select(e,'Choose a Region',['Central','East','South','West'],'Central')
    zones.append(control('Choose a Region',18,55,224))
    zones.append(text('Regions per Product',441,6,380,28,10))
    field = 'Presence'
    e.add_calculated_field(field,'[Reach] + IF CONTAINS([Regions],[Parameters].[Choose a Region]) THEN "Sold" ELSE "Absent" END',
                           datatype='string', role='dimension')
    def palette(n, hue):
        return {str(j)+status:palette[j-1] for j in range(1,5)
                for status,palette in [('Sold',COLORS),('Absent',PALE)]}
    for n, (box, hue) in enumerate(zip(boxes, COLORS), 1):
        name = '1 region' if n==1 else 'all 4 regions' if n==4 else f'{n} regions'
        zones.extend([text(f'{counts[n]/total:.1%}', 431+(n-1)*103,40,98,37,14,hue),
                      text(f'{counts[n]} products\nsell in {name}',429+(n-1)*103,81,102,42,8,hue),
                      sheet(name,*box)])
        e.add_worksheet(name)
        e.configure_layered_chart(name,columns=['MIN(X)'],rows=['MIN(Y)'],panes=[dict(axis='MIN(Y)',mark_type='Polygon',path='Vertex',detail='Product',
                          color=field, color_map=palette(n,hue), tooltip=['ATTR(Regions)'])],
                          filters=[dict(column='Reach',values=[str(n)])])
        e.configure_custom_tooltip(name,[dict(field='Product',bold=True),dict(text='\nSold in   '),
                                         dict(field='ATTR(Regions)')])
        unclutter(e,name,hide_axes=True,hide_gridlines=True,hide_zeroline=True,axis_style={'encodings':[{'field':k,'scope':scope,'type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':0,'max':1} for k,scope in [('MIN(X)','cols'),('MIN(Y)','rows')]]},pane_mark_style={'has-stroke':'true','stroke-color':'#ffffff',
                                          'mark-labels-show':'false'})
    zones.append(text('Each color represents a set of products by the number of regions the product is sold in. Each box inside each segment is an individual product.\nPick a region to highlight the products that have sold in that region. Lighter colors indicate products not sold in the region selected.',6,644,838,54,8))
    dashboard(e,zones)


if __name__ == "__main__":
    build()
