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


W,H,DASH=1200,850,'Where do sub-categories succeed'
COLORS={'High sales':'#414487','High profit ratio':'#22b88b','High customers':'#badf19','Axis':'#777777'}


def model(hp,db,target):
    data=query(db,'SELECT "Sub-Category",SUM("Sales"),SUM("Profit")/SUM("Sales"),COUNT(DISTINCT "Customer Name") FROM @table GROUP BY 1')
    low=[min(r[j] for r in data) for j in range(1,4)]
    high=[max(r[j] for r in data) for j in range(1,4)]
    rows=[]
    for name,*values in data:
        levels=[(x-a)/(b-a) for x,a,b in zip(values,low,high)]
        winner=list(COLORS)[levels.index(max(levels))]
        for i,h in enumerate(levels):
            rows.append((name,winner,*values,i,h,str(i)))
    for i in range(3):
        for j in range(2):
            rows.append(('Axis '+str(i),'Axis',None,None,None,i,float(j),str(j)))
    extract(hp,target,[('Sub-Category','s'),('Strength','s'),('Sales','n'),('Profit ratio','n'),('Customers','i'),
        ('Metric','i'),('Level','n'),('Path','s')],rows)
    render.limits=(low,high)


def render(e):
    low,high=render.limits
    for key,fmt in [('Sales','c$#,##0'),('Profit ratio','p0.0%'),('Customers','n#,##0')]:
        e.set_field_format(key,fmt)
    terms=[]
    for j,field in enumerate(['Sales','Profit ratio','Customers']):
        x='MIN(['+field+'])'
        terms.append(f'WHEN {j} THEN ({x}-WINDOW_MIN({x}))/(WINDOW_MAX({x})-WINDOW_MIN({x}))')
    e.add_calculated_field('Position',"IF MIN([Strength])='Axis' THEN MIN([Level]) ELSE CASE MIN([Metric]) "+' '.join(terms)+" END END",table_calc='Table')
    e.add_worksheet('Profiles')
    e.configure_layered_chart('Profiles',columns=['MIN(Metric)'],rows=['Position'],table_calc_overrides={'Position':[dict(ordering_type='Field',ordering_field='Sub-Category')]},
        panes=[dict(axis='Position',mark_type='Line',detail='Sub-Category',path='Path',color='ATTR(Strength)',color_map=COLORS,
            tooltip=['MIN(Sales)','MIN(Profit ratio)','MIN(Customers)'],mark_style={'size':'0.85','mark-markers-mode':'all','line-interpolation':'linear'})])
    clean(e,'Profiles',hide_axes=True,axis_style={'encodings':[
        dict(field='MIN(Metric)',scope='cols',range_type='fixed',min=-0.50,max=2.50),
        dict(field='Position',scope='rows',range_type='fixed',min=-0.01,max=1.01)]})
    e.configure_custom_tooltip('Profiles',[dict(field='Sub-Category',bold=True),dict(text='   /   '),dict(field='Strength'),
        dict(text='\nSales    '),dict(field='MIN(Sales)'),dict(text='\nProfit ratio    '),dict(field='MIN(Profit ratio)'),
        dict(text='\nCustomers    '),dict(field='MIN(Customers)')])
    e.add_worksheet('Legend')
    e.configure_chart('Legend',mark_type='Text',columns=['Strength'],label='Strength',color='Strength',color_map=COLORS,
        filters=[dict(column='Strength',values=list(COLORS)[:3])])
    clean(e,'Legend',hide_axes=True,disable_tooltip=True,axis_style={'per_field':[dict(field='Strength',scope='cols',attr='display',value='false')]},pane_datalabel_style={'font-size':'12','font-weight':'bold'})
    zones=[text('WHERE DO SUB-CATEGORIES SUCCEED?',16,5,478,44,16),text('HOVER OVER THE LEGEND TO HIGHLIGHT',494,11,493,34,10),
        sheet('Legend',12,46,578,42),sheet('Profiles',207,125,802,658)]
    for i,(label,fmt) in enumerate(zip(['SALES','PROFIT RATIO','CUSTOMERS'],['${:,.0f}','{:.0%}','{:,}'])):
        for y,v in [(87,high),(784,low)]:
            zones.append(text(label+'   '+fmt.format(v[i]),105+i*390,y,227,37,10))
    dashboard(e,zones+[text('#WORKOUTWEDNESDAY2018    /   WEEK 49    /   ANN JACKSON',386,819,510,27,10,'#22a78b')])
    e.add_dashboard_action(DASH,'highlight',source_sheet='Legend',target_sheet='Profiles',fields=['Strength'],event_type='on-hover')


if __name__ == '__main__':
    build()
