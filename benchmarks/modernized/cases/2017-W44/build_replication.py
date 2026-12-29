"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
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


W, H, DASH = 800, 800, 'Customer Cohorts'
YEARS = {'2012':'#628bbc','2013':'#c6bb32','2014':'#bc7393','2015':'#779b86'}


def model(hp, db, target):
    sql = '''WITH monthly AS (
        SELECT "Customer Name" AS person, DATE_TRUNC('month',"Order Date") AS m, SUM("Sales") AS sales
        FROM "Extract"."Extract" GROUP BY 1,2
    ) SELECT person, m, sales, MIN(m) OVER (PARTITION BY person), MAX(m) OVER (PARTITION BY person),
        MAX(m) OVER () FROM monthly'''
    records = []
    for person, m, sales, first, last, end in db.execute_list_query(sql):
        row = (person, date(m.year,m.month,1), sales)
        records.append((*row, 'Gained', str(first.year)))
        if last.year < end.year:
            records.append((*row, 'Lost', str(last.year)))
    extract(hp,target,[('Customer','s'),('Month','d'),('Sales','n'),('Group type','s'),('Cohort','s')],records)


def render(e):
    e.add_parameter('Customers',datatype='string',default_value='Lost',domain_type='list',allowed_values=['Gained','Lost'])
    e.add_calculated_field('Visible',"IF [Group type]=[Parameters].[Customers] THEN 'Yes' ELSE 'No' END",datatype='string',role='dimension')
    e.add_calculated_field('Trend title',"'Sales Over Time for Customers ' + [Group type]",datatype='string',role='dimension')
    e.set_field_format('Month','*mmm yyyy')
    e.set_field_format('Sales','c$#,##0')
    zones = [text(DASH,12,6,770,47,19)]
    for mode, x, verb, heading in [('Gained',8,'gain','Joining Year'), ('Lost',405,'lose','Leaving Year')]:
        zones.extend([text(f'How many customers do we {verb} each year?',x,57,386,26,12),
            text(f'Click a year to see sales for customers {mode.lower()}',x,84,386,25,10,'#df7d37'),
            text(heading,x+142,111,190,21,10), sheet(mode,x,133,387,218)])
        e.add_worksheet(mode)
        e.configure_chart(mode,mark_type='Bar',columns=['Cohort'],rows=['COUNTD(Customer)'],label='COUNTD(Customer)',
            color='Cohort',color_map=YEARS,detail='Group type',filters=[dict(column='Group type',values=[mode])])
        e.configure_worksheet_style(mode,hide_table_dividers=True,hide_gridlines=True,hide_col_field_labels=True,
            axis_style={'per_field':[dict(field='COUNTD(Customer)',scope='rows',attr='display',value='false')]},
            pane_mark_style={'mark-labels-show':'true','size':'0.75','has-stroke':'true','stroke-color':'#323232'})
        e.configure_custom_tooltip(mode,[dict(field='COUNTD(Customer)',bold=True),dict(text=f' customers {mode.lower()} in '),dict(field='Cohort')])
    e.add_worksheet('Heading')
    e.configure_chart('Heading',mark_type='Text',label='Trend title',filters=[dict(column='Visible',values=['Yes'])])
    e.configure_worksheet_style('Heading',disable_tooltip=True,pane_cell_style={'font-size':'15','text-align':'left'})
    e.add_worksheet('Monthly sales')
    e.configure_chart('Monthly sales',mark_type='Line',columns=['EXACTDATE(Month)'],rows=['SUM(Sales)'],tooltip=['MIN(Month)'],
        color='Cohort',color_map=YEARS,filters=[dict(column='Visible',values=['Yes'])])
    e.configure_worksheet_style('Monthly sales',hide_table_dividers=True,pane_mark_style={'size':'0.8'})
    e.configure_custom_tooltip('Monthly sales',[dict(text='Cohort   '),dict(field='Cohort',bold=True),
        dict(text='\n'),dict(field='MIN(Month)'),dict(text='   •   Sales   '),dict(field='SUM(Sales)')])
    dashboard(e,zones+[sheet('Heading',8,360,603,46),zone('paramctrl',625,352,165,59,parameter='Customers',mode='compact'),
                       sheet('Monthly sales',7,411,786,382)])
    for mode in ['Gained','Lost']:
        e.add_dashboard_action(DASH,action_type='parameter',source_sheet=mode,source_field='Group type',
            target_parameter='Customers',aggregation='attr',clear_behavior='keep-current',caption='Show customers '+mode.lower())


if __name__ == '__main__':
    build()
