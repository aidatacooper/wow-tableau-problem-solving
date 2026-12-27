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


W, H, DASH = 600, 600, 'Week 40'
DARK, GREY, RED = '#414141', '#6b6b6b', '#f36754'


def model(hp, db, target):
    totals = defaultdict(lambda: defaultdict(float))
    query = '''SELECT "Region", "Category", "Sub-Category", EXTRACT(YEAR FROM "Order Date"), SUM("Sales")
               FROM "Extract"."Extract" GROUP BY 1,2,3,4'''
    for region,cat,sub,year,sales in db.execute_list_query(query):
        for area in (region,'All'):
            totals[area,cat,sub][int(year)] += sales
    records = []
    for (region,cat,sub),sales in sorted(totals.items()):
        history = '\n'.join(f'{y}  ${sales[y]:,.0f}'+(' ▼' if y>2015 and sales[y]<sales[y-1] else '') for y in range(2015,2019))
        history += '\n2018 vs 2015  ' + ('▼ Down' if sales[2018]<sales[2015] else 'No decline')
        for year in range(2015,2019):
            header = year==2015
            records.append((region,cat,sub,'  ' if header else str(year),sales[year],
                            '▼ ' if header and sales[2018]<sales[2015] else '',
                            sub if header else f'${sales[year]:,.0f}',
                            ' ▼' if not header and sales[year]<sales[year-1] else '\u2003',history))
    extract(hp,target,[(k,'n' if k=='Amount' else 's') for k in
            ('Market','Category','Product','Year','Amount','Long decline','Display','Annual decline','History')],records)


def render(e):
    e.add_parameter('Region',datatype='string',default_value='Central',domain_type='list',
                    allowed_values=['All','Central','East','South','West'])
    e.add_calculated_field('Visible','IF [Market]=[Parameters].[Region] THEN "Show" ELSE "Hide" END',datatype='string',role='dimension')
    # Use a non-printing row key. The first data column already contains the name and decline marker.
    e.add_calculated_field('Row key', 'CASE [Product] ' + ' '.join(
        'WHEN "'+s+'" THEN "'+('\u2800'*(i+1))+'"' for i,s in enumerate([
            'Accessories','Appliances','Art','Binders','Bookcases','Chairs','Copiers','Envelopes',
            'Fasteners','Furnishings','Labels','Machines','Paper','Phones','Storage','Supplies','Tables'])) + ' END',
        datatype='string',role='dimension')
    name = 'Sales comparison'
    e.add_worksheet(name)
    e.configure_chart(name,mark_type='Shape',rows=['Category','Row key'],detail='Product',columns=['Year'],
        filters=[dict(column='Visible',values=['Show'])],tooltip=['History','Market'],
        label='Display',label_extra=['Long decline','Annual decline'],
        label_runs=[dict(field='Long decline',fontcolor=RED),dict(field='Display',fontcolor='#ffffff',fontsize='10'),
                    dict(field='Annual decline',fontcolor=RED)])
    bands = [dict(scope='rows',attr=key,value=value) for key,value in
             [('band-color',GREY),('band-size','1'),('band-level','0')]]
    e.configure_worksheet_style(name,background_color=DARK,hide_col_field_labels=True,hide_row_field_labels=True,
        hide_table_dividers=True,hide_sort_controls=True,table_formats=bands,
        header_formats=[dict(field='Row key',attr='width',value='4'),dict(field='Category',attr='font-size',value='10'),dict(field='Category',attr='color',value='#eeeeee'),dict(field='Year',attr='color',value='#eeeeee'),*bands],
        # Keep a row-sized hover target behind the label without obscuring the bands.
        pane_mark_style={'size':'1.5','mark-color':DARK,'mark-transparency':'1',
                         'mark-labels-show':'true','mark-labels-cull':'false'},
        pane_datalabel_style={'text-align':'right','vertical-align':'center'})
    e.add_calculated_field('Trend year',"IF LEN(TRIM([Year]))=0 THEN 2015 ELSE INT([Year]) END")
    e.add_calculated_field('Down',"IF CONTAINS([Annual decline],'▼') THEN '▼' ELSE '' END",datatype='string',role='dimension',field_type='nominal')
    e.add_worksheet('Annual sales')
    e.set_field_format('Amount','c$#,##0')
    e.configure_layered_chart('Annual sales',columns=['MIN(Trend year)'],rows=['SUM(Amount)'],panes=[dict(axis='SUM(Amount)',mark_type='Line',detail='Product',path='Year',label='ATTR(Down)')],filters=[dict(column='Visible',values=['Show'])])
    e.configure_custom_label('Annual sales',[dict(field='ATTR(Down)',fontcolor=RED,bold=True)])
    e.configure_worksheet_style('Annual sales',hide_gridlines=True,hide_row_field_labels=True,hide_col_field_labels=True,pane_mark_style={'mark-color':GREY,'mark-markers-mode':'all','mark-labels-show':'true','mark-labels-mode':'all'},axis_style={'encodings':[dict(field='MIN(Trend year)',scope='cols',min=2014.8,max=2018.2,**{'type':'space','attr':'space','class':'0','range-type':'fixed','field-type':'quantitative'})],'per_field':[dict(field='MIN(Trend year)',scope='cols',attr='title',value='Year'),dict(field='SUM(Amount)',scope='rows',attr='title',value='Sales')]})
    # cwtwb 0.28 binds tooltip dimensions as ATTR, but detail as an unaggregated dimension.
    e.configure_custom_tooltip(name,[dict(field='Product',bold=True),dict(text=' ('),dict(field='Category'),dict(text=')\n'),dict(field='Year'),dict(text=': '),dict(field='Display',bold=True),dict(text='\n'),dict(sheet=dict(name='Annual sales',filter_fields=['Product'],maxwidth=425,maxheight=205))])
    title = text('WHERE ARE SUB-CATEGORY SALES DOWN?',0,0,600,51,18,'#ffffff')
    footer = text('       #WORKOUTWEDNESDAY     |     WEEK 40     |     @LUKESTANKE',0,562,600,38,10,'#eeeeee')
    for box in (title,footer):
        box['style']={'background-color':DARK}
    dashboard(e,[title,zone('paramctrl',0,51,228,60,parameter='Region',mode='compact',style={'background-color':DARK,'color':'#eeeeee'}),
                 text('▼  2018 vs 2015     /     ▼  vs prior year',228,51,372,60,11,RED) | {'style':{'background-color':DARK}},
                 sheet(name,0,111,600,451),footer])


if __name__ == "__main__":
    build()
