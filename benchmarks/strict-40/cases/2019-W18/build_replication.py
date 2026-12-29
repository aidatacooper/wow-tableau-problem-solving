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


W, H, DASH = 1500, 900, 'Compare quarterly performance'
COLORS = {'Earlier':'#b4b7b7','Later':'#2cb5c0'}


def model(hp,db,target):
    series = defaultdict(list)
    totals = defaultdict(float)
    qstart = {}
    for day, sales in db.execute_list_query('''SELECT "Order Date", SUM("Sales") FROM "Extract"."Extract" GROUP BY 1 ORDER BY 1'''):
        q = (day.month-1)//3
        label = f'{day.year} Q{q+1}'
        start = date(day.year,3*q+1,1)
        qstart[label] = start
        dt = date(day.year,day.month,day.day)
        totals[label] += sales
        series[label].append((dt,(dt-start).days+1,totals[label],sales))
    records = []
    for a in sorted(series):
        for b in sorted(series):
            left,right = sorted((a,b))
            delta = totals[right]/totals[left]-1
            kpi = 'Change Comparisons' if a==b else f'{delta:+.0%}'
            for q in sorted({a,b}):
                for day,n,run,sales in series[q]:
                    records.append((a,b,q,'Later' if q==right else 'Earlier',day,n,run,sales,kpi,
                                    qstart[left]+timedelta(days=n-1),qstart[right]+timedelta(days=n-1),q[5:]+" "+q[:4]))
    extract(hp,target,[('First','s'),('Second','s'),('Quarter','s'),('Period','s'),('Ordered','d'),('Day','i'),
                       ('Running','n'),('Sales','n'),('Change','s'),('Previous date','d'),('Recent date','d'),('Quarter Label','s')],records)


def render(e):
    quarters=[f'{year} Q{q}' for year in range(2015,2019) for q in range(1,5)]
    for name,default in [('Quarter A','2015 Q1'),('Quarter B','2016 Q1')]:
        e.add_parameter(name,datatype='string',default_value=default,domain_type='list',allowed_values=quarters)
    e.add_calculated_field('Selection','IF [First]=[Parameters].[Quarter A] AND [Second]=[Parameters].[Quarter B] THEN "Keep" ELSE "Skip" END',datatype='string',role='dimension')
    keep=[dict(column='Selection',values=['Keep'])]
    for field in ['Sales','Running']:
        e.set_field_format(field,'c$#,##0')
    e.add_calculated_field('Latest','IF [First]>[Second] THEN RIGHT([First],2)+" "+LEFT([First],4) ELSE RIGHT([Second],2)+" "+LEFT([Second],4) END',datatype='string',role='dimension')
    e.add_calculated_field('Prior','IF [First]<[Second] THEN RIGHT([First],2)+" "+LEFT([First],4) ELSE RIGHT([Second],2)+" "+LEFT([Second],4) END',datatype='string',role='dimension')
    e.add_worksheet('Difference')
    e.add_calculated_field('Title X','MIN(0.365)')
    e.add_calculated_field('Change X','MIN(0.867)')
    e.configure_layered_chart('Difference',columns=['Title X','Change X'],axis_shelf='cols',synchronized=True,
        panes=[dict(axis='Title X',mark_type='Text',label='Latest',labels=['Prior'],
            label_runs=[dict(text='LET’S COMPARE QUARTERLY SALES PERFORMANCE  |  ',fontsize='17',bold=True),
                        dict(text='NOW COMPARING ',fontsize='12'),dict(field='Latest',fontsize='13',bold=True,fontcolor=COLORS['Later']),
                        dict(text=' AGAINST ',fontsize='12'),dict(field='Prior',fontsize='13',bold=True,fontcolor=COLORS['Earlier'])]),
            dict(axis='Change X',mark_type='Text',label='Change',labels=['Latest','Prior'],
                label_runs=[dict(text='\n\n',fontsize='13'),dict(field='Change',fontsize='22',bold=True),
                            dict(text='\nCHANGE BETWEEN ',fontsize='9'),dict(field='Prior',fontsize='9'),
                            dict(text=' AND ',fontsize='9'),dict(field='Latest',fontsize='9')])],filters=keep)
    e.configure_worksheet_style('Difference',hide_axes=True,hide_gridlines=True,hide_table_dividers=True,
        hide_zeroline=True,disable_tooltip=True,hide_borders=True,hide_band_color=True,
        pane_cell_style={'text-align':'center','vertical-align':'center'},
        pane_mark_style={'mark-labels-show':'true','mark-labels-cull':'false'},
        axis_style={'encodings':[dict(field='Title X',type='space',scope='cols',attr='space',
                    **{'class':'0','field-type':'quantitative','range-type':'fixed','min':'0','max':'1'})]})
    e.add_worksheet('Total')
    e.configure_chart('Total',mark_type='Bar',columns=['Quarter'],rows=['SUM(Sales)'],color='Period',color_map=COLORS,
        label='SUM(Sales)',label_extra=['Quarter Label'],filters=keep,
        label_runs=[dict(field='SUM(Sales)',fontsize='15',bold=True,fontcolor='#333333'),
                    dict(text='\n',fontsize='9'),dict(field='Quarter Label',fontsize='9',fontcolor='#333333')])
    e.configure_custom_tooltip('Total',[dict(field='Quarter Label',bold=True),dict(text='\n'),dict(field='SUM(Sales)',bold=True),
        dict(text=' IN TOTAL SALES')])
    e.configure_worksheet_style('Total',hide_gridlines=True,hide_col_field_labels=True,hide_table_dividers=True,
        hide_row_label='Quarter',pane_mark_style={'size':'1.34','mark-labels-show':'true','mark-labels-cull':'false'},
        pane_datalabel_style={'text-align':'center','vertical-align':'bottom','color-mode':'user'},
        axis_style={'per_field':[dict(field='SUM(Sales)',scope='rows',attr='display',value='false'),
                                 dict(field='Quarter',scope='cols',attr='display',value='false')]})
    e.add_worksheet('Cumulative')
    e.set_field_format('Recent date','*mmm d')
    e.set_field_format('Previous date','*mmm d')
    e.set_field_format('Ordered','*m/d/yyyy')
    axes=['Previous date','Recent date']
    e.configure_layered_chart('Cumulative',columns=['EXACTDATE(Previous date)','EXACTDATE(Recent date)'],rows=['SUM(Running)'],axis_shelf='cols',synchronized=False,
        panes=[dict(axis='EXACTDATE('+fld+')',mark_type='Line',color='Period',color_map=COLORS,detail='Quarter',
                    path='MIN(Day)',tooltip=['MIN(Ordered)','MIN(Day)'],mark_style={'size':'0.88','line-interpolation':'linear'})
               for fld in axes],filters=keep)
    for i in range(2):
        e.configure_custom_tooltip('Cumulative',[dict(field='MIN(Ordered)',bold=True),dict(text=' | '),dict(field='MIN(Day)',bold=True),
            dict(text=' DAYS INTO THE QUARTER\n'),dict(field='SUM(Running)',bold=True),dict(text=' IN TOTAL SALES')],pane_index=i)
    e.configure_worksheet_style('Cumulative',hide_gridlines=True,hide_zeroline=True,hide_table_dividers=True,
        header_formats=[dict(field='EXACTDATE('+fld+')',attr='color',value=COLORS[period])
                        for fld,period in zip(axes,['Earlier','Later'])],
        axis_style={'per_field':[dict(field='SUM(Running)',scope='rows',attr='title',value='TOTAL SALES')]+
            [dict(field='EXACTDATE('+fld+')',scope='cols',attr='title',value='') for fld in axes]})
    dashboard(e,[sheet('Difference',0,20,1499,116),sheet('Cumulative',15,137,1100,740),
        sheet('Total',1127,161,358,681),
        zone('paramctrl',1120,1,172,53,parameter='Quarter A',mode='compact'),
        zone('paramctrl',1301,1,172,53,parameter='Quarter B',mode='compact')])


if __name__ == '__main__':
    build()
