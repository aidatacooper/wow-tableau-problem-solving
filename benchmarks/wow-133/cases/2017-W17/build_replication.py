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


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


W, H, DASH = 850, 700, 'Product spread'
COLORS = ['#4f81bc','#fc9120','#4caa48','#ba79a9']
PALE = ['#b2d5f2','#ffcb94','#a9db99','#dbb5d2']


def model(hp, db, target):
    from collections import Counter
    areas = defaultdict(set)
    for product, region in db.execute_list_query(f'SELECT "Product Name","Region" FROM {TABLE}'):
        areas[product].add(region)
    records = [(product, str(len(regions)), ', '.join(sorted(regions)), 1)
               for product, regions in sorted(areas.items())]
    extract(hp, target, [('Product','s'),('Reach','s'),('Regions','s'),('Weight','i')], records)
    return Counter(len(r) for r in areas.values())


def render(e, counts):
    total = sum(counts.values())
    side = round(822*(counts[1]+counts[2])/total)
    top = round(495*counts[4]/(counts[4]+counts[3]))
    cut = round(495*counts[2]/(counts[1]+counts[2]))
    x = 14+822-side
    boxes = [(x,139+cut,side,495-cut), (x,139,side,cut),
             (14,139+top,822-side,495-top), (14,139,822-side,top)]
    zones = [text('How many regions do products sell in?',16,2,813,45,18)]
    e.add_calculated_field('Breakdown',"CASE [Reach] "+' '.join("WHEN '%s' THEN '%s products in %s region%s'"%(j,counts[j],j,'s' if j>1 else '') for j in range(1,5))+" END",datatype='string',role='dimension')
    e.add_calculated_field('Fraction','[Weight]/'+str(total)+'.0')
    e.set_field_format('Fraction','p0.0%')
    e.add_worksheet('Summary')
    e.configure_chart('Summary',mark_type='Text',columns=['Reach'],color='Reach',color_map={str(j):v for j,v in enumerate(COLORS,1)},label='SUM(Fraction)',label_extra=['Breakdown'],label_runs=[dict(field='SUM(Fraction)',bold=True,fontsize=17),dict(text='\n'),dict(field='Breakdown',fontsize=10)])
    unclutter(e,'Summary',header_formats=[dict(field='Reach',attr='color',value='#FFFFFF'),dict(field='Reach',attr='font-size',value='1')],pane_cell_style={'text-align':'center'})
    zones.append(sheet('Summary',14,50,822,86))
    field = 'Reach'
    targets=[]
    def palette(n, hue):
        return {str(j):v for j,v in enumerate(COLORS,1)}
    for n, (box, hue) in enumerate(zip(boxes, COLORS), 1):
        name = 'One region' if n==1 else f'{n} regions'
        zones.append(sheet(name,*box));targets.append(name)
        e.add_worksheet(name)
        e.configure_chart(name, mark_type='Square', detail='Product', size='SUM(Weight)',
                          color=field, color_map=palette(n,hue), tooltip=['Regions'],
                          filters=[dict(column='Reach',values=[str(n)])])
        e.configure_custom_tooltip(name,[dict(field='Product',bold=True),dict(text=' is sold in '),dict(field='Reach'),dict(text=' regions.')])
        unclutter(e,name,pane_mark_style={'has-stroke':'true','stroke-color':'#ffffff',
                                          'mark-labels-show':'false'})
    zones.append(text('One tile per product. Hover over a tile to check its sales regions.',17,643,812,48,11))
    dashboard(e,zones)
    e.add_dashboard_action(DASH,action_type='highlight',source_sheets=['Summary'],target_sheets=targets,fields=['Reach'],caption='Highlight regional reach')


if __name__ == "__main__":
    build()
