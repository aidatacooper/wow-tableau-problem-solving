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
                last_month = model(hp, db, target)
        editor = connect(target)
        render(editor, last_month)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


W, H, DASH = 1200, 900, 'Top and Bottom Highlights'
OPTIONS = ['TOP CATEGORY PER REGION','BOTTOM CATEGORY PER REGION','TOP & BOTTOM PER REGION',
           'TOP OVERALL','BOTTOM OVERALL','TOP & BOTTOM OVERALL']


def model(hp, db, target):
    monthly = defaultdict(dict)
    query = '''SELECT "Region", "Category", DATE_TRUNC('month',"Order Date")::DATE, SUM("Sales")
               FROM "Extract"."Extract" WHERE "Order Date" BETWEEN DATE '2017-01-01' AND DATE '2018-12-31'
               GROUP BY 1,2,3 ORDER BY 1,2,3'''
    for region,cat,dt,amount in db.execute_list_query(query):
        monthly[region,cat][date(dt.year,dt.month,1)] = amount
    totals = {key:sum(series.values()) for key,series in monthly.items()}
    records = []
    for (region,cat),series in monthly.items():
        total = totals[region,cat]
        local = [v for (r,c),v in totals.items() if r==region]
        def rank(values):
            return 'Top' if total==max(values) else 'Bottom' if total==min(values) else 'Other'
        for dt,sales in series.items():
            records.append((region,cat,dt,sales,total,rank(local),rank(totals.values()),26500,
                            total if dt==date(2018,1,1) else None,
                            sales if dt==max(series) else None))
    extract(hp,target,[('Region','s'),('Category','s'),('Month','d'),('Sales','n'),('Total','n'),
                       ('Local rank','s'),('Overall rank','s'),('Ceiling','i'),('Summary','n'),('Latest','n')],records)
    return {(region,cat):v[max(v)] for (region,cat),v in monthly.items()}


def render(e,last_month):
    aliases = {str(i):name for i,name in enumerate(OPTIONS,1)}
    e.add_parameter('SHOW ME',datatype='string',default_value=OPTIONS[2],domain_type='list',
                    allowed_values=OPTIONS)
    e.add_calculated_field('Chosen','CASE [Parameters].[SHOW ME] ' + ' '.join(
        f'WHEN "{option}" THEN {i}' for i,option in aliases.items())+' END',datatype='integer',role='dimension')
    def dimension(name,formula):
        e.add_calculated_field(name,formula,datatype='string',role='dimension')
    dimension('Heading','CASE [Chosen] '+ ' '.join(
        f'WHEN {i} THEN "SHOW ME THE {option}"' for i,option in aliases.items())+' END')
    dimension('Rank group','IF [Chosen]<=3 THEN [Local rank] ELSE [Overall rank] END')
    dimension('Highlight','''IF ([Chosen]=1 OR [Chosen]=4) AND [Rank group]="Bottom" THEN "Other"
        ELSEIF ([Chosen]=2 OR [Chosen]=5) AND [Rank group]="Top" THEN "Other"
        ELSE [Rank group] END''')
    dimension('Sales month','DATENAME("month",[Month])+" "+STR(YEAR([Month]))')
    dimension('Caption','IF NOT ISNULL([Summary]) THEN "TOTAL SALES" ELSE "" END')
    e.set_field_format('Summary','c$#,##0')
    for field in ['Sales','Total','Latest']:
        e.set_field_format(field,'c$#,##0')
    e.set_field_format('Month','*mmm yyyy')
    e.add_worksheet('Title')
    e.configure_chart('Title',mark_type='Text',label='Heading')
    e.configure_worksheet_style('Title',pane_cell_style={'font-size':'17','text-align':'left','vertical-align':'center'},disable_tooltip=True)
    name = 'Monthly sales'
    e.add_worksheet(name)
    e.configure_layered_chart(name,columns=['Region','EXACTDATE(Month)'],rows=['Category','SUM(Ceiling)','SUM(Sales)'],
        panes=[dict(axis='SUM(Ceiling)',mark_type='Area',color='Highlight',label='MIN(Summary)',
                    color_map={'Top':'#a1c8c3','Bottom':'#f3cb99','Other':'#f5f5f5'},tooltip=['SUM(Sales)','MIN(Total)','Caption','MIN(Latest)','Sales month'],
                    mark_style={'mark-labels-show':'true','mark-labels-mode':'all','mark-labels-cull':'false','mark-transparency':'255'}),
               dict(axis='SUM(Sales)',mark_type='Line',tooltip=['Sales month'],
                    mark_style={'mark-color':'#555555','size':'0.86','mark-labels-show':'false'})])
    e.configure_custom_label(name,[dict(field='ATTR(Caption)'),dict(text='\n'),dict(field='MIN(Summary)',bold=True)],pane_index=0)
    for i in range(2):
        e.configure_custom_tooltip(name,[dict(field='Sales month',bold=True),dict(text='\n'),dict(field='Category'),
            dict(text=' in the '),dict(field='Region'),dict(text=' region had sales of $'),dict(field='SUM(Sales)',bold=True)],pane_index=i)
    axes = [dict(field=f,scope='rows',attr='display',value='false') for f in ['SUM(Ceiling)','SUM(Sales)']]
    axes.append(dict(field='EXACTDATE(Month)',scope='cols',attr='title',value=' '))
    e.configure_worksheet_style(name,hide_col_field_labels=True,hide_row_field_labels=True,hide_gridlines=True,
        hide_zeroline=True,hide_sort_controls=True,panes_style=[dict(datalabel_style={'font-size':'8'}),{}],axis_style={'per_field':axes,'encodings':[
            dict(field='EXACTDATE(Month)',scope='cols',min='#2016-12-31 00:00:00#',max='#2018-12-01 00:00:00#',range_type='fixed',**{'class':'0'}),
            dict(field='SUM(Ceiling)',scope='rows',min=0,max=26500,range_type='fixed',**{'class':'0'}),
            dict(field='SUM(Sales)',scope='rows',range_type='fixed',min=-2450,max=27000,fold='true',**{'class':'0'})]},
        label_formats=[dict(field='EXACTDATE(Month)',attr='text-format',value='*mmm yyyy')])
    # Highlight changes only the background, never the month or sales amount.
    # Keep a margin beneath the line and anchor each latest value within it.
    latest = []
    for row,category in enumerate(sorted({cat for region,cat in last_month})):
        for col,region in enumerate(sorted({region for region,cat in last_month})):
            amount=last_month[region,category]
            latest.append(zone('text',278+276*col-(14 if col==3 else 0),312+232*row,82,23,
                runs=[dict(text=f'${amount:,.0f}',font_alignment='2',font_size=8,bold=True,font_color='#181818')],
                style={'margin':'0','padding':'0'}))
    dashboard(e,[sheet('Title',10,8,820,42),text('SALES BY REGION & CATEGORY',12,48,630,31,11),
        zone('paramctrl',879,8,308,65,parameter='SHOW ME',mode='compact'),sheet(name,10,82,1178,774),*latest,
        text('#WORKOUTWEDNESDAY WEEK 41',10,860,500,34,10),text('WORKOUT BY: @ANNJACKSON',945,860,247,34,10)])


if __name__ == "__main__":
    build()
