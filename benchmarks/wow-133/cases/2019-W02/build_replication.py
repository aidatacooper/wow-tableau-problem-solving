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


W, H, DASH = 1200, 800, 'Order Sales Spread by Region'
COLORS = {'Central':'#afaad2','East':'#d4bd3e','South':'#4bb0bd','West':'#98d5c2',
          'Central selected':'#51438c','East selected':'#907410','South selected':'#036778','West selected':'#247660'}


def model(hp, db, target):
    query = '''SELECT "Region", "Order ID", "Order Date", "Customer Name", SUM("Sales")
               FROM "Extract"."Extract" GROUP BY 1,2,3,4 ORDER BY 1,2'''
    records = []
    for region,key,dt,customer,sales in db.execute_list_query(query):
        day = date(dt.year,dt.month,dt.day)
        weekday = (day.weekday()+1)%7
        week = (day.day-1+(day.replace(day=1).weekday()+1)%7)//7
        jitter = int(sha256(key.encode()).hexdigest()[:8],16)/2**32
        records.append((region,key,customer,sales,jitter,day.isoformat(),day,
                        day.strftime('%m %b').upper(),weekday,5-week))
    extract(hp,target,[('Region','s'),('Order ID','s'),('Customer','s'),('Sales','n'),('Jitter','n'),
        ('Day','s'),('Order Date','d'),('Month','s'),('Weekday','i'),('Week','i')],records)


def render(e):
    e.add_parameter('HOW TO USE',datatype='integer',default_value='2',domain_type='list',
                    allowed_values=['1','2'],allowed_aliases={'1':'FILTER','2':'HIGHLIGHTER'})
    e.add_set('Picked days','Day',members=[])
    def calc(key,expr,kind='real'):
        e.add_calculated_field(key,expr,datatype=kind,role='dimension' if kind=='string' else 'measure')
    e.add_calculated_field('Included','[Picked days] OR { FIXED : MAX(IF [Picked days] THEN 1 ELSE 0 END) }=0',datatype='boolean',role='dimension')
    calc('Selected sales','IF [Included] THEN [Sales] END')
    calc('Shown sales','IF [Parameters].[HOW TO USE]=2 OR [Included] THEN [Sales] END')
    calc('Shown','IF ISNULL([Shown sales]) THEN "No" ELSE "Yes" END','string')
    calc('Low','{ FIXED [Region] : MIN([Shown sales]) }')
    calc('High','{ FIXED [Region] : MAX([Shown sales]) }')
    calc('Position','IF [High]=[Low] THEN 0.5 ELSE ([Sales]-[Low])/([High]-[Low]) END')
    calc('Selected position','IF [Included] THEN [Position] END')
    calc('Tone','''IF [Parameters].[HOW TO USE]=2 AND [Picked days] AND
        { FIXED : COUNT([Selected sales]) } < { FIXED : COUNT([Sales]) }
        THEN [Region]+" selected" ELSE [Region] END''','string')
    e.add_calculated_field('Selected date','IF [Included] THEN [Order Date] END',datatype='date',role='dimension',field_type='quantitative')
    for field in ['Sales','Selected sales']:
        e.set_field_format(field,'c$#,##0')
    e.set_field_format('Selected date','*m/d/yyyy')
    visible = [dict(column='Shown',values=['Yes'])]
    def style(name,x,y,limits,mark):
        encodings = []
        for field,scope,pair in [(x,'cols',limits[0]),(y,'rows',limits[1])]:
            encodings.append(dict(field=field,scope=scope,range_type='fixed',min=pair[0],max=pair[1],**{'class':'0'}))
        e.configure_worksheet_style(name,background_color='#f5f5f5',hide_gridlines=True,hide_zeroline=True,
            hide_col_field_labels=True,hide_row_field_labels=True,hide_sort_controls=True,pane_mark_style=mark,
            axis_style={'encodings':encodings,'per_field':[dict(field=f,scope=s,attr='display',value='false')
                        for f,s in [(x,'cols'),(y,'rows')]]})
    # Discrete cells keep the calendar stationary during rectangular selection.
    # A continuous pair of axes turns dragging into pan in the Cloud viewer.
    calc('Day column', 'STR([Weekday])', 'string')
    calc('Week row', 'STR(5 - [Week])', 'string')
    e.add_worksheet('Calendar')
    e.configure_chart('Calendar',mark_type='Square',columns=['Month','Day column'],rows=['Week row'],
                      detail='Day',tooltip=['COUNTD(Order ID)'])
    e.configure_custom_tooltip('Calendar',[dict(field='Day',bold=True),dict(text='   /   Orders  '),
                                           dict(field='COUNTD(Order ID)')])
    e.configure_worksheet_style('Calendar',background_color='#f5f5f5',hide_gridlines=True,
        hide_col_field_labels=True,hide_row_field_labels=True,hide_sort_controls=True,
        header_formats=[dict(field=f,attr='color',value='#F5F5F5') for f in ['Day column','Week row']],pane_mark_style={'mark-color':'#df698e','size':'1.6'},
        axis_style={'per_field':[dict(field=f,scope=s,attr='display',value='false')
                       for f,s in [('Day column','cols'),('Week row','rows')]]})
    e.add_worksheet('Jitterplot')
    e.configure_chart('Jitterplot',mark_type='Circle',columns=['Region','AVG(Jitter)'],rows=['AVG(Position)'],
        detail='Order ID',color='Tone',color_map=COLORS,filters=visible,
        tooltip=['Customer','Day','SUM(Sales)','AVG(Selected position)'])
    style('Jitterplot','AVG(Jitter)','AVG(Position)',[(-0.045,1.045),(-0.05,1.05)],{'size':'1.26','mark-transparency':'190'})
    e.configure_custom_tooltip('Jitterplot',[dict(field='Customer',bold=True),dict(text='\n'),dict(field='Order ID'),
        dict(text='   /   '),dict(field='Day'),dict(text='\nOrder sales:   '),dict(field='SUM(Sales)')])
    receipt = e.add_reference_line('Jitterplot',axis_field='AVG(Position)',value_field='AVG(Selected position)',
               scope='per-pane',formula='average',label_type='none',tooltip='Selected average')
    e.configure_reference_line_style('Jitterplot',receipt.split("'")[1],{'line-pattern-only':'dotted','stroke-size':2,'stroke-color':'#888888'})
    e.add_worksheet('Selection averages')
    e.configure_chart('Selection averages',mark_type='Text',columns=['Region'],filters=visible,label='AVG(Selected sales)',
                      label_runs=[dict(text='SELECTION AVG: '),dict(field='AVG(Selected sales)',bold=True)])
    e.configure_worksheet_style('Selection averages',background_color='#f5f5f5',hide_col_field_labels=True,
        axis_style={'per_field':[dict(field='Region',scope='cols',attr='display',value='false')]},
        pane_cell_style={'text-align':'center','vertical-align':'center'})
    e.add_worksheet('Dates')
    e.configure_chart('Dates',mark_type='Text',label='MIN(Selected date)',label_extra=['MAX(Selected date)'],
        label_runs=[dict(text='AVERAGE BASED ON SELECTED DATES IN CALENDAR  (BETWEEN '),dict(field='MIN(Selected date)',bold=True),
                    dict(text=' & '),dict(field='MAX(Selected date)',bold=True),dict(text=')')])
    e.configure_worksheet_style('Dates',disable_tooltip=True,pane_cell_style={'text-align':'left','font-size':'9'})
    dashboard(e,[text('ORDER SALES SPREAD BY REGION',10,7,542,48,21),
        zone('paramctrl',12,54,250,73,parameter='HOW TO USE',mode='list'),
        text('Drag across dates to select.\nClick a gap to clear.',276,58,266,62,10),
        sheet('Calendar',550,5,640,119),sheet('Jitterplot',10,130,1180,583),
        sheet('Selection averages',10,713,1180,45),sheet('Dates',10,758,800,39),
        text('#WORKOUTWEDNESDAY 2019 WEEK 2  |  @ANNJACKSON',815,760,380,37,9)])
    e.add_dashboard_set_action(DASH,'Calendar','Picked days',event_type='on-select',caption='Choose order dates',
                               clear_option='exclude-all',single_select=False,selection_mode='assign')


if __name__ == "__main__":
    build()
