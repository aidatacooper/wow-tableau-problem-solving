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


W, H, DASH = 1300, 800, 'Weekly orders'
COLORS = {'CONSUMER':'#98b832','CORPORATE':'#d85768','HOME OFFICE':'#24acb6'}


def model(hp, db, target):
    # One order can contain several subcategories. Only the tooltip expands that grain.
    detail = defaultdict(list)
    cohorts = defaultdict(dict)
    query = '''SELECT "Region", "Segment", "Order Date", "Order ID", "Sub-Category",
                      SUM("Sales"), SUM("Quantity") FROM "Extract"."Extract" GROUP BY 1,2,3,4,5'''
    for region, segment, dt, order, product, sales, qty in db.execute_list_query(query):
        day = date(dt.year, dt.month, dt.day)
        week = day - timedelta(days=(day.weekday()+1)%7)
        detail[order].append((product, sales, int(qty)))
        for scope in ['All',region]:
            cohorts[scope,segment.upper(),week][order] = day
    records = []
    amounts = {o:sum(x[1] for x in rows) for o,rows in detail.items()}
    for (scope,segment,week), orders in sorted(cohorts.items()):
        for rank, order in enumerate(sorted(orders,key=lambda o:(-amounts[o],o)),1):
            for product, sales, qty in detail[order]:
                records.append((scope,segment,week,order,orders[order],rank,len(orders),product,sales,qty))
    extract(hp,target,[('Region','s'),('Segment','s'),('Week','d'),('Order ID','s'),('Ordered','d'),
                       ('Position','i'),('Orders','i'),('Sub-Category','s'),('Sales','n'),('Quantity','i')],records)


def render(e):
    e.set_field_format('Sales','c$#,##0.00')
    e.set_field_format('Week','*mmm d')
    # Each order belongs to one region. Use its All copy even when Forest is regional.
    # Order ID on Detail also keeps standalone Basket exports at order/subcategory grain.
    e.add_calculated_field('Sales shade',"IF SUM([Sales]) < 25 THEN '1' ELSEIF SUM([Sales]) < 100 THEN '2' ELSEIF SUM([Sales]) < 250 THEN '3' ELSEIF SUM([Sales]) < 500 THEN '4' ELSE '5' END",datatype='string',role='dimension')
    e.add_worksheet('Basket')
    e.add_calculated_field('Units','"Qty   "+STR([Quantity])',datatype='string',role='dimension')
    e.add_calculated_field('Block','1.0')
    e.configure_chart('Basket',mark_type='Bar',rows=['Sub-Category','Units'],columns=['MIN(Block)'],detail='Order ID',tooltip=['SUM(Quantity)'],
        filters=[dict(column='Region',values=['All'])],color='Sales shade',color_map={'1':'#FFF4E8','2':'#FFE0B8','3':'#FFBB78','4':'#FD9846','5':'#EC6A08'},label='SUM(Sales)')
    e.configure_worksheet_style('Basket',hide_row_field_labels=True,hide_col_field_labels=True,hide_gridlines=True,hide_zeroline=True,hide_axes=True,
        pane_mark_style={'size':'1.75','mark-labels-show':'true'},pane_datalabel_style={'text-align':'center','vertical-align':'center'},
        header_formats=[dict(field='Sub-Category',attr='width',value='105'),dict(field='Units',attr='width',value='62')],
        axis_style={'encodings':[dict(field='MIN(Block)',scope='cols',range_type='fixed',min=0,max=1,**{'class':'0'})]})
    e.add_worksheet('Forest')
    e.configure_layered_chart('Forest',columns=['EXACTDATE(Week)'],rows=['Segment','MAX(Orders)','MIN(Position)'],
        panes=[dict(axis='MAX(Orders)',mark_type='Bar',color='Segment',color_map=COLORS,mark_style={'size':'0.12'}),
               dict(axis='MIN(Position)',mark_type='Circle',color='Segment',color_map=COLORS,detail='Order ID',
                    size='SUM(Sales)',tooltip=['SUM(Quantity)'],mark_style={'size':'1.5','mark-transparency':'152'})],
        filters=[dict(column='Region',values=['All'],ui_domain='database')])
    e.configure_custom_tooltip('Forest',[dict(field='Order ID',bold=True),dict(text='    •    '),dict(field='Segment'),
        dict(text='\nSales    '),dict(field='SUM(Sales)',bold=True),dict(text='      Quantity    '),dict(field='SUM(Quantity)'),
        dict(text='\n'),dict(sheet=dict(name='Basket',filter_fields=['Order ID'],maxwidth=420,maxheight=320))],pane_index=1)
    e.configure_worksheet_style('Forest',size_style=dict(field='SUM(Sales)',max_size='1.25',min_size='0.18',type='rangesize'),hide_gridlines=True,hide_row_field_labels=True,hide_col_field_labels=True,
        header_formats=[dict(field='Segment',attr='width',value='118')],
        axis_style={'per_field':[dict(field='MIN(Position)',scope='rows',attr='display',value='false'),
                                dict(field='MAX(Orders)',scope='rows',attr='title',value='ORDERS')]})
    dashboard(e,[text('2018 WEEKLY ORDERS & SALES BY SEGMENT',24,12,745,52,21),
        text('Hover over an order for its basket. Larger circles represent more sales.',25,67,805,35,11),
        zone('filter',819,14,158,71,worksheet='Forest',field='Region',mode='dropdown',values='database'),
        text('Each tree groups one week.\nIts height counts distinct orders.',1000,15,285,80,11),
        sheet('Forest',15,109,1265,635),text('WORKOUT WEDNESDAY    /    2019 WEEK 06',865,754,418,32,10)])


if __name__ == '__main__':
    build()
