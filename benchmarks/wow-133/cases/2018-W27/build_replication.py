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


from itertools import combinations
W,H,DASH=1250,900,'Annual sales by subcategory'
COLORS={'Good':'#0084c6','Poor':'#ff0080','Other years':'#b5b8b9'}


def model(hp,db,target):
    years=set()
    data=defaultdict(dict)
    for c,s,y,sale in query(db,'SELECT "Category","Sub-Category",EXTRACT(YEAR FROM "Order Date"),SUM("Sales") FROM @table GROUP BY 1,2,3'):
        data[c.upper(),s.upper()][int(y)]=sale
        years.add(int(y))
    rows=[(c,s,str(y),v) for (c,s),values in data.items() for y,v in values.items()]
    extract(hp,target,[('Category','s'),('Sub-Category','s'),('Year','s'),('Annual sales','n')],rows)

def render(e):
    e.add_shared_filter('Year',all_members=True)
    calc=e.add_calculated_field
    calc('Center line','0.5')
    calc('Years','{ EXCLUDE [Year] : COUNTD([Year]) }')
    calc('Average','{ EXCLUDE [Year] : AVG([Annual sales]) }')
    calc('Latest','{ EXCLUDE [Year] : MAX([Year]) }',datatype='string',role='dimension',field_type='nominal')
    calc('Standing',"IF MIN([Year])<>MIN([Latest]) THEN 'Other years' ELSEIF SUM([Annual sales])>MIN([Average]) THEN 'Good' ELSE 'Poor' END",datatype='string')
    e.set_field_format('Annual sales','c$#,##0')
    e.set_field_format('Average','c$#,##0')
    calc('Explanation',"IF MIN([Year])<>MIN([Latest]) THEN '' ELSE CHAR(10)+'Sales was '+(IF SUM([Annual sales])>MIN([Average]) THEN 'above ' ELSE 'below ' END)+STR(INT(MIN([Years])))+' year average.' END",datatype='string')
    e.add_worksheet('Annual sales comparison')
    e.configure_chart('Annual sales comparison',mark_type='Circle',columns=['SUM(Annual sales)'],rows=['Category','Sub-Category','MIN(Center line)'],
        color='AGG(Standing)',color_map=COLORS,detail='Year',tooltip=['MIN(Average)','MIN(Years)','AGG(Explanation)'],sort_field='Sub-Category',
        sort_descending='SUM(Annual sales)',filters=[])
    e.add_reference_line('Annual sales comparison',axis_field='SUM(Annual sales)',value_field='SUM(Annual sales)',scope='per-cell',formula='average',label_type='custom',label='Avg: <Value>')
    ref=e.add_reference_line('Annual sales comparison',axis_field='MIN(Center line)',value_field='MIN(Center line)',scope='per-cell',formula='average',label_type='none')
    e.configure_reference_line_style('Annual sales comparison',ref.split("'")[1],{'stroke-color':'#D8D8D8','stroke-size':'1','line-pattern-only':'solid'})
    e.configure_custom_tooltip('Annual sales comparison',[dict(field='Sub-Category',bold=True),dict(text='\n'),dict(field='Year'),dict(text=' sales was $'),dict(field='SUM(Annual sales)',bold=True),dict(text='\n\n\u00a0'),dict(field='AGG(Explanation)')])
    e.configure_worksheet_style('Annual sales comparison',hide_row_field_labels=True,hide_gridlines=True,hide_zeroline=True,
        axis_style={'encodings':[{'field':'MIN(Center line)','scope':'rows','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':0,'max':1}],'per_field':[dict(field='MIN(Center line)',attr='display',scope='rows',value='false'),dict(field='SUM(Annual sales)',attr='title',scope='cols',value='ANNUAL SALES')]},
        pane_mark_style={'size':'1.6','mark-transparency':'230'},table_formats=[dict(scope='rows',attr=k,value=v) for k,v in [('band-color','#F7F7F7'),('band-size','1'),('band-level','0')]],pane_cell_style={'font-size':'10'},header_formats=[dict(field='MIN(Center line)',attr='display',value='false'),dict(field='Category',attr='font-size',value='14'),dict(field='Category',attr='width',value='143'),
        dict(field='Sub-Category',attr='width',value='110')])
    e.add_worksheet('Legend')
    calc('Key',"IF [Year]={ FIXED : MAX([Year]) } THEN (IF [Annual sales]>{ FIXED [Sub-Category] : AVG([Annual sales]) } THEN 'Good' ELSE 'Poor' END) ELSE 'Other years' END",datatype='string',role='dimension',field_type='nominal')
    calc('Legend order',"CASE [Key] WHEN 'Good' THEN '1' WHEN 'Poor' THEN '2' ELSE '3' END",datatype='string',role='dimension',field_type='nominal')
    calc('Legend text','UPPER([Key])',datatype='string',role='dimension',field_type='nominal')
    e.configure_chart('Legend',mark_type='Text',columns=['Legend order'],label='Legend text',color='Key',color_map=COLORS)
    e.configure_custom_label('Legend',[dict(field='Legend text',fontsize=10,fontcolor='#333333'),dict(text='\n●',fontsize=15)])
    clean(e,'Legend',hide_axes=True,disable_tooltip=True,header_formats=[dict(field='Legend order',attr='display',value='false'),dict(field='Legend order',attr='color',value='#FFFFFF')])
    head=dict(type='container',direction='horizontal',fixed_size=77,children=[dict(type='text',text='How do current year sales compare to previous?',font_size=21,fixed_size=665),dict(type='filter',field='Year',worksheet='Annual sales comparison',mode='checkdropdown',fixed_size=162),dict(type='worksheet',name='Legend',show_title=False,fit='entire')])
    e.add_dashboard(DASH,1250,900,layout=dict(type='container',direction='vertical',children=[head,dict(type='worksheet',name='Annual sales comparison',fit='entire',show_title=False),dict(type='text',text='WORKOUT WEDNESDAY    /    WEEK 27    /    ANN JACKSON',font_size=10,fixed_size=35)]))
    e.set_active_dashboard(DASH)
if __name__ == '__main__':
    build()
