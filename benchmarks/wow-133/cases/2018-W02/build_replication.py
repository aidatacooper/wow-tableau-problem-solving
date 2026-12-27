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


W, H, DASH = 1000, 800, 'Fiscal Date Running Sum'
COLORS = dict(zip(map(str,range(2013,2018)),['#59a14f','#4e79a7','#f28e2b','#e15759','#76b7b2']))


def model(hp, db, target):
    days = query(db, 'SELECT "Order Date", SUM("Sales") FROM @table GROUP BY 1 ORDER BY 1')
    rows = []
    for start in range(1,13):
        running = defaultdict(float)
        for d,sales in days:
            year = d.year - (d.month < start)
            running[year] += sales
            anchor = date(2019 if d.month >= start else 2020, d.month, d.day) if start >= 3 else date(2020 if d.month >= start else 2021,d.month,d.day)
            rows.append((start,str(year),anchor,date(d.year,d.month,d.day),sales,running[year]))
    extract(hp,target,[('Start','i'),('Fiscal Year','s'),('Alignment','d'),('Ordered','d'),('Daily Sales','n'),('Running Sum','n')],rows)


def render(e):
    parameter(e,'Fiscal Month Start',range(1,13),6,'integer')
    keep=select(e,'[Start]=[Parameters].[Fiscal Month Start]')
    e.set_field_format('Alignment','*mmm dd')
    for f in ['Running Sum','Daily Sales']:
        e.set_field_format(f,'c$#,##0')
    e.add_worksheet('Running sales')
    e.configure_chart('Running sales',columns=['EXACTDATE(Alignment)'],rows=['SUM(Running Sum)'],mark_type='Line',
        color='Fiscal Year',label='Fiscal Year',color_map=COLORS,tooltip=['MIN(Ordered)','SUM(Daily Sales)'],filters=keep)
    e.configure_custom_tooltip('Running sales',[dict(text='Fiscal Year:  '),dict(field='Fiscal Year',bold=True),dict(text='\n'),dict(field='MIN(Ordered)'),dict(text='\nRunning Sum of Sales:  '),dict(field='SUM(Running Sum)',bold=True)])
    clean(e,'Running sales',label_formats=[dict(field='EXACTDATE(Alignment)',attr='text-format',value='*mmm dd')],
          axis_style={'per_field':[dict(field=f,scope=s,attr='title',value=' ') for f,s in [('EXACTDATE(Alignment)','cols'),('SUM(Running Sum)','rows')]]},
          pane_mark_style={'size':'0.88','line-interpolation':'linear','mark-labels-show':'true','mark-labels-mode':'line-ends',
              'mark-labels-line-first':'false','mark-labels-line-last':'true','mark-labels-cull':'false'})
    dashboard(e,[text(DASH,23,7,950,63,30,'#666666'),control('Fiscal Month Start',342,78,316),sheet('Running sales',6,142,986,648)])


if __name__ == '__main__':
    build()
