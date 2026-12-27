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


from decimal import Decimal, ROUND_HALF_UP

W, H, DASH = 500, 700, 'Profit Variance'
STEPS = [25, 50, 100, 250, 500, 1000]
PALETTE = {'Accessories':'#78c4d5', 'Copiers':'#cdcf78', 'Machines':'#ec8ca5', 'Phones':'#90aed0'}


def model(hp, db, target):
    counts = defaultdict(lambda: defaultdict(int))
    query = '''SELECT "Sub-Category", "Order ID", SUM(CAST("Profit" AS NUMERIC(18,6)))
               FROM "Extract"."Extract" WHERE "Category"='Technology' GROUP BY 1,2'''
    for cat, order, profit in db.execute_list_query(query):
        for step in STEPS:
            center = int((Decimal(str(profit))/step).quantize(1, rounding=ROUND_HALF_UP))*step
            if abs(profit) <= 1500 and abs(center) <= 1500:
                counts[step,center][cat] += 1
    records = []
    for (step,center), bins in sorted(counts.items()):
        records.append((step,center,str(center),max(bins.values()),min(bins,key=lambda name:(-bins[name],name)),
                        *(bins.get(key) for key in PALETTE),
                        '\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007Accessories are\n\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007mostly profitable' if step==100 and center==100 else '',
                        '\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007Machines have high\n\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007\u2007profit variability' if step==100 and center==0 else ''))
    extract(hp,target,[('Width','i'),('Profit','i'),('Bin','s'),('Peak','i'),('Leader','s'),
                       *((name,'i') for name in PALETTE),('Gain','s'),('Spread','s')], records)


def render(e):
    e.add_parameter('Round to',datatype='integer',default_value='100',domain_type='list',
                    allowed_values=list(map(str,STEPS)),default_format='c$#,##0')
    e.add_calculated_field('Active','IF [Width]=[Parameters].[Round to] THEN "Yes" ELSE "No" END',datatype='string',role='dimension')
    e.set_field_format('Profit','c$#,##0')
    e.add_calculated_field('Bar Width','[Width] * 1.0',datatype='real',role='measure')
    bar = dict(mark_type='Bar', detail='Bin', size='SUM(Bar Width)',
               mark_sizing=dict(mark_sizing_setting='marks-scaling-on', mark_alignment='mark-alignment-center',
                                use_custom_mark_size=False, custom_mark_size_in_axis_units=1.0))
    active = dict(column='Active',values=['Yes'])
    zones = [dict(type='text',text='P R O F I T   V A R I A N C E',font_size=18,font_color='#467bbb',fixed_size=52),dict(type='text',text='All orders rounded to the nearest selected increment.',font_size=11,fixed_size=35),dict(type='paramctrl',parameter='Round to',mode='compact',fixed_size=80)]
    for i,(name,color) in enumerate(PALETTE.items()):
        e.add_worksheet(name)
        value = 'SUM('+name+')'
        e.configure_layered_chart(name,columns=['SUM(Profit)'],rows=['SUM(Peak)',value],
            filters=[active],panes=[
                dict(**bar,axis='SUM(Peak)',color='Leader',
                     color_map=dict(zip(PALETTE,['#d9edf1','#efefd9','#fae0e7','#dbe5f2']))),
                dict(**bar,axis=value,mark_style={'mark-color':color,'mark-labels-cull':'false','mark-labels-show':'true' if i in (0,2) else 'false'},**({'label':'Gain' if i==0 else 'Spread'} if i in (0,2) else {}))])
        axes = [dict(field=field,scope='rows',range_type='fixed',min=0,max=999,scale='log',
                     **{'class':'0'},**extra) for field,extra in [('SUM(Peak)',{}),(value,{'synchronized':'true','fold':'true'})]]
        axes.append(dict(field='SUM(Profit)',scope='cols',range_type='fixed',min=-1550,max=1550,**{'class':'0'}))
        formats = [dict(field=value,scope='rows',attr='display',value='false'),
                   dict(field='SUM(Peak)',scope='rows',attr='title',value='Orders (Log)')]
        if i<3:
            formats.append(dict(field='SUM(Profit)',scope='cols',attr='display',value='false'))
        e.configure_worksheet_style(name,pane_datalabel_style={'font-size':'8','text-align':'right','vertical-align':'top'},hide_table_dividers=True,background_color='#f5f5f5' if i%2==0 else '#ffffff',
                                    axis_style=dict(encodings=axes,per_field=formats))
        for j,f in enumerate(['SUM(Peak)',value]):
            e.configure_custom_tooltip(name,[dict(text=name,bold=True),dict(text='   Rounded profit: $'),dict(field='SUM(Profit)'),dict(text='   Orders: '),dict(field=f)],pane_index=j)
        zones.append(dict(type='container',direction='horizontal',fixed_size=110 if i<3 else 160,children=[dict(type='text',text=name,font_size=10,fixed_size=91),dict(type='worksheet',name=name,show_title=False,fit='entire')]))
    zones.append(dict(type='text',text='#WorkoutWednesday   /   2018 Week 28   /   Luke Stanke',font_size=10))
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',children=zones))
    e.set_active_dashboard(DASH)
if __name__=='__main__':build()
