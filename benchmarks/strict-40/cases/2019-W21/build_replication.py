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
                shades = model(hp, db, target)
        editor = connect(target)
        render(editor,tmp,shades)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


import csv

W, H, DASH = 1200, 1300, 'Manufacturer profit and sales'
PALETTE = ['#a50026','#d73027','#f46d43','#fdae61','#fee08b','#ffffbf','#d9ef8b','#a6d96a','#66bd63','#1a9850','#006837']


def model(hp, db, target):
    mapping = ROOT/'inputs/manufacturers.csv'
    if sha256(mapping.read_bytes()).hexdigest() != '846441ac61cb9469781e4e5fc474db11440bd4c814d0da3dadc4a2b131935a5d':
        raise ValueError('Manufacturer mapping changed')
    with mapping.open(encoding='utf8',newline='') as stream:
        vendors = {r['Product']:r['Manufacturer'] for r in csv.DictReader(stream)}
    groups = defaultdict(lambda:defaultdict(lambda:[0.,0.]))
    for reg, sub, item, sales, profit in db.execute_list_query('''SELECT "Region","Sub-Category","Product Name","Sales","Profit" FROM "Extract"."Extract"'''):
        for scope in ('All',reg):
            pair = groups[scope,sub.upper()][vendors.get(item,item).upper()]
            pair[0] += sales
            pair[1] += profit
    rows = []
    for (scope,sub), brands in sorted(groups.items()):
        overall = sum(v[1] for v in brands.values())/sum(v[0] for v in brands.values())
        best = max(brands,key=lambda b:brands[b][0])
        for brand,(amount,profit) in sorted(brands.items()):
            ratio = profit/amount
            shade = str(max(0,min(100,round(50+50*ratio))))+('_top' if brand==best else '')
            rows.append((scope,sub,brand,amount,profit,ratio,shade,overall/len(brands),
                         brand if brand==best else '', '\n\nTOP SELLING MANUFACTURER WITHIN SUB-CATEGORY' if brand==best else '',
                         -0.888, f'{brand} | {sub}\nSales:    '+f'\u0024{amount:,.0f}\nProfit Ratio:    {ratio:.0%}'))
    extract(hp,target,[('Region','s'),('Sub-Category','s'),('Manufacturer','s'),('Sales','n'),('Profit','n'),
                       ('Profit ratio','n'),('Shade','s'),('Sort key','n'),('Leader','s'),('Standing','s'),
                       ('Header X','n'),('Description','s')],rows)
    return {row[6] for row in rows}


def dot(k,tmp):
    "Draw a transparent, outlined mark, interpolating RdYlGn over [-1,1]."
    from struct import pack
    from zlib import crc32, compress
    index,step = divmod(int(k.split('_')[0]),10)
    a,b = [bytes.fromhex(PALETTE[j][1:]) for j in (index,min(10,index+1))]
    rgb = bytes(round(u + (v-u)*step/10) for u,v in zip(a,b))
    ink = b'\x00\x00\x00'
    raw = bytearray()
    for y in range(80):
        raw.append(0)
        for x in range(80):
            dist = ((x-39.5)**2 + (y-39.5)**2)**0.5
            raw.extend(ink if dist>=37.5 or (k.endswith('_top') and y>=40) else rgb)
            raw.append(min(255,max(0,round((40-dist)*255))))
    def block(kind,v):
        return pack('>I',len(v))+kind+v+pack('>I',crc32(kind+v))
    asset = Path(tmp)/('ratio_'+k+'.png')
    asset.write_bytes(b'\x89PNG\r\n\x1a\n'+block(b'IHDR',pack('>IIBBBBB',80,80,8,6,0,0,0))+
                      block(b'IDAT',compress(raw))+block(b'IEND',b''))
    return str(asset)


def render(e,tmp,shades):
    e.add_worksheet('Profitability')
    e.set_field_format('Sales','c$#,##0')
    e.set_field_format('Profit ratio','p0%')
    shapes = {k:dot(k,tmp) for k in sorted(shades)}
    e.configure_layered_chart('Profitability',rows=['Sub-Category'],columns=['SUM(Profit ratio)','MIN(Header X)'],
        axis_shelf='cols', synchronized=True,panes=[
            dict(axis='SUM(Profit ratio)',mark_type='Shape',shape='Shade',size='SUM(Sales)',detail='Manufacturer',
                 detail_extra=['Description','Standing'], label='Leader',
                 shape_map={k:'Manufacturer/'+Path(v).name for k,v in shapes.items()}),
            dict(axis='MIN(Header X)',mark_type='Text',label='Sub-Category',label_runs=[dict(field='Sub-Category',fontsize='15',fontcolor='#b6b6b6')])
        ],sort_descending='SUM(Sort key)',sort_field='Sub-Category',
        filters=[dict(column='Region',values=['All'],ui_domain='database')])
    e.set_shape_palette('Shade',shapes,palette='Manufacturer')
    e.configure_custom_tooltip('Profitability',[dict(field='Description'),dict(field='Standing',bold=True)],pane_index=0)
    e.configure_custom_tooltip('Profitability',[dict(field='Sub-Category')],pane_index=1)
    e.configure_worksheet_style('Profitability',hide_row_field_labels=True,hide_gridlines=True,hide_table_dividers=True,
        hide_row_label='Sub-Category',hide_col_field_labels=True,
        panes_style={'1':dict(mark_style={'size':'3.1','mark-labels-show':'true','mark-labels-cull':'false'},
                       datalabel_style={'font-size':'9','font-weight':'bold','text-align':'center','vertical-align':'bottom'}),
                     '2':dict(mark_style={'mark-labels-show':'true','mark-labels-cull':'false'},
                         datalabel_style={'font-size':'20','color':'#c0c0c0','text-align':'right','vertical-align':'center'})},
        axis_style={'encodings':[dict(field='SUM(Profit ratio)',type='space',scope='cols',attr='space',
                    **{'class':'0','field-type':'quantitative','range-type':'fixed','min':'-1.025','max':'0.55'})],
                    'per_field':[dict(field='MIN(Header X)',scope='cols',attr='display',value='false'),
                                 dict(field='SUM(Profit ratio)',scope='cols',attr='title',value='PROFIT RATIO')]},
        size_style=dict(field='SUM(Sales)',max_size='5.9',min_size='0.38',type='rangesize'))
    dashboard(e,[text('PROFITABILITY & SALES BY MANUFACTURER & SUB-CATEGORY',85,0,1000,38,16),
        text('BLACK DENOTES TOP SELLING MANUFACTURER WITHIN SUB-CATEGORY',150,32,900,19,9),
        zone('filter',1050,1,144,55,worksheet='Profitability',field='Region',mode='dropdown',values='database'),
        sheet('Profitability',0,53,1200,1216),text('WORKOUT WEDNESDAY    /    2019 WEEK 21',760,1272,421,25,9)])


if __name__ == '__main__':
    build()
