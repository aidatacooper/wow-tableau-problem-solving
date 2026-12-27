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


from calendar import month_abbr,month_name
W,H,DASH=650,600,'Two rolling quarters'


def model(hp,db,target):
    periods=defaultdict(float)
    for y,m,sales in query(db,'SELECT EXTRACT(YEAR FROM "Order Date"),EXTRACT(MONTH FROM "Order Date"),SUM("Sales") FROM @table GROUP BY 1,2'):
        for start in range(1,13):
            offset=(int(m)-start)%12
            if offset<6:
                name='Q'+str(1+offset//3)
                key=start+offset//3
                group='Quarter'
            else:
                name=month_abbr[int(m)]
                key=int(m)
                group='Month'
            periods[month_name[start],str(int(y)),name,group,-key]+=sales
    extract(hp,target,[('Beginning','s'),('Year','s'),('Period','s'),('Unit','s'),('Sequence','i'),('Sales','n')],
            [(*key,value) for key,value in periods.items()])


def render(e):
    parameter(e,'Starting Month',list(month_name)[1:],'May')
    keep=select(e,'[Beginning]=[Parameters].[Starting Month]')
    keep.append(dict(column='Year',values=[str(y) for y in range(2014,2018)],ui_domain='database'))
    e.set_field_format('Sales','c$#,##0')
    string(e,'Ordinal',"RIGHT('00'+STR(-[Sequence]),2)")
    e.add_worksheet('Periods')
    e.configure_chart('Periods',mark_type='Bar',columns=['Ordinal','Period'],rows=['SUM(Sales)'],color='Unit',
        color_map={'Quarter':'#4e79a7','Month':'#bab0ac'},filters=keep)
    e.configure_custom_tooltip('Periods',[dict(field='Period',bold=True),dict(text=' Sales\n'),dict(field='SUM(Sales)')])
    e.configure_worksheet_style('Periods',header_formats=[dict(field='Ordinal',attr='color',value='#FFFFFF'),dict(field='Ordinal',attr='font-size',value='1'),dict(field='Period',attr='font-size',value='9')],hide_table_dividers=True,hide_col_field_labels=True,pane_mark_style={'size':'0.75'})
    dashboard(e,[text('How do Q1 and Q2 compare to other months?',22,6,460,46,14),sheet('Periods',6,55,484,502),
        zone('filter',493,9,152,125,worksheet='Periods',field='Year',mode='checklist',values='database'),
        control('Starting Month',493,143,152),text('WORKOUT WEDNESDAY   /   WEEK 5       DESIGN BY ANDY KRIEBEL',13,563,628,32,10)])


if __name__ == '__main__':
    build()
