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


W,H,DASH=800,800,'State sales mix'
PALETTES={'Technology':('#a5a03a','#cecc73'),'Office Supplies':('#438eae','#91bdcd'),'Furniture':('#677a9b','#9aaec8')}


def model(hp,db,target):
    table=defaultdict(dict)
    categories={}
    for state,cat,sub,amt in query(db,'SELECT "State","Category","Sub-Category",SUM("Sales") FROM @table GROUP BY 1,2,3'):
        table[state][sub]=amt
        categories[sub]=cat
    rows=[]
    render.choices=sorted(categories)
    for sel in render.choices:
        cat=categories[sel]
        labels=[sel,'Rest of '+cat,'All Others']
        for i,state in enumerate(sorted(table)):
            values=table[state]
            total=sum(values.values())
            chosen=values.get(sel,0.)
            same=sum(v for k,v in values.items() if categories[k]==cat)
            for j,v in enumerate([chosen,same-chosen,total-same]):
                rows.append((sel,state,str(i//7),str(j+1),labels[j],cat+str(j),v,total,v/total,0,f'{labels[j]}\n${v:,.2f} ({v/total:.1%})'))
    extract(hp,target,[('Target','s'),('State','s'),('Band','s'),('Order','s'),('Bucket','s'),('Tone','s'),
        ('Sales','n'),('State sales','n'),('Share','n'),('Baseline','i'),('Breakdown','s')],rows)


def render(e):
    parameter(e,'Sub-Category',render.choices,'Accessories')
    keep=select(e,'[Target]=[Parameters].[Sub-Category]')
    colors={cat+str(j):color for cat,pair in [('Technology',['#9D9B3D','#CECB76']),('Office Supplies',['#90728F','#B9A0B4']),('Furniture',['#E15759','#FF9888'])] for j,color in enumerate(pair+['#D3D3D3'])}
    for key in ('Sales','State sales'):
        e.set_field_format(key,'c$#,##0.00')
    e.set_field_format('Share','p0.0%')
    e.add_worksheet('Legend')
    e.configure_chart('Legend',mark_type='Text',columns=['Order'],color='Tone',color_map=colors,label='Bucket',filters=keep,
        label_runs=[dict(text='▌ ',fontsize='15'),dict(field='Bucket',fontsize='12')])
    clean(e,'Legend',hide_axes=True,disable_tooltip=True,header_formats=[dict(field='Order',attr='color',value='#FFFFFF')],pane_cell_style={'text-align':'center','vertical-align':'center'})
    zones=[text('#WorkoutWednesday Week 50    How much does',3,3,424,55,13),control('Sub-Category',430,0,169),text('make up of total sales?',600,3,197,55,11),sheet('Legend',75,60,650,46)]
    for band in range(7):
        name='States '+str(band+1)
        e.add_worksheet(name)
        e.configure_layered_chart(name,columns=['State'],rows=[],panes=[dict(mark_type='Pie',wedge_size='SUM(Sales)',color='Tone',color_map=colors,tooltip=['ATTR(Breakdown)'],mark_style={'size':'1.16'})],filters=keep+[dict(column='Band',values=[str(band)])])
        clean(e,name,hide_axes=True,header_formats=[dict(field='State',attr='font-size',value='8')])
        e.configure_custom_tooltip(name,[dict(field='State',bold=True),dict(text=' | '),dict(field='ATTR(Breakdown)',bold=True)])
        zones.append(sheet(name,11,115+band*91,778,90))
    dashboard(e,zones+[text('WORKOUT WEDNESDAY 2018    /    WEEK 50    /    LUKE STANKE',152,762,595,30,10)])


if __name__ == '__main__':
    build()
