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
    return zone('text', x, y, w, h, text=title, font_size=size, font_color='#333333',font_family='Calibri',bold=size>=10)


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
                info = model(hp, db, target)
        editor = connect(target)
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'


def select(e, name, options, default):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=options)


def gate(e, name, condition):
    e.add_calculated_field(name, f'IF {condition} THEN "Keep" ELSE "Skip" END',
                           datatype='string', role='dimension')
    return [dict(column=name, values=['Keep'])]


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


W, H, DASH = 600, 800, 'Dow Jones calendar'
COLORS = {'Big fall':'#BE1E2D','Fall':'#F15A4A','Small fall':'#F8B6AD','Flat':'#dddddd',
          'Small gain':'#C7C8CA','Gain':'#939598','Big gain':'#45545d','No quote':'#efefef'}


def model(hp,db,target):
    from bisect import bisect_right
    rows=[]
    def week(d):
        jan=date(d.year,1,1)
        return ((d-jan).days+(jan.weekday()+1)%7)//7+1
    history=[(date(dt.year,dt.month,dt.day),v) for dt,v in db.execute_list_query('SELECT * FROM '+TABLE+' ORDER BY 1')]
    first={k:min(week(d) for d,v in history if d.month==k) for k in range(1,13)}
    for d,change in history:
        j=week(d)-first[d.month]
        flag='No quote' if change is None else list(COLORS)[bisect_right([-2,-1,-.25,.25,1,2],change)]
        values=(str(d.year),d.strftime('%B'),float(j),str(d.weekday()+1),str(d.day),d.isoformat(),change,flag,
                str((d.month-1)%3+1),'Q'+str((d.month-1)//3+1),d.strftime('%a'),float(5-j),1.0,8.0 if d.weekday()==2 and d.day<=7 else None)
        rows.append(values)
    extract(hp,target,[('Year','s'),('Month','s'),('Week Index','n'),('Weekday','s'),('Day','s'),('Trade date','s'),
                       ('Index Change','n'),('Movement','s'),('Column Number','s'),('Quarter','s'),('Day name','s'),('Floor','n'),('Records','n'),('Heading','n')],rows)
    return sorted(set(r[0] for r in rows))

def render(e,years):
    select(e,'Pick a Year',years,years[-1])
    f=gate(e,'Year selection','[Year]=[Parameters].[Pick a Year]')
    n='Trading days';e.add_worksheet(n)
    for k in ['Index Change','Week Index','Records']:e.set_field_format(k,'n0.000')
    a,b='MIN(Floor)','MIN(Heading)'
    tools=['ATTR(Day name)','AVG(Week Index)','ATTR(Year)','AVG(Records)','AVG(Index Change)']
    e.configure_layered_chart(n,columns=['Column Number','Weekday'],rows=['Quarter',a,b],filters=f,panes=[
        dict(axis=a,mark_type='GanttBar',detail='Trade date',label='Day',size='AVG(Records)',color='AVG(Index Change)',tooltip=tools[:3],mark_style={'size':'1.989','mark-labels-show':'true','mark-labels-cull':'false','has-stroke':'true','stroke-color':'#FFFFFF'}),
        dict(axis=b,mark_type='Circle',detail='Trade date',label='Month',tooltip=tools,mark_style={'size':'0.015','mark-color':'#333333','mark-labels-show':'true','mark-labels-cull':'false'})])
    e.configure_custom_tooltip(n,[dict(text='Day of Date:\t'),dict(field='Day'),dict(text='\nColumn Number:\t'),dict(field='Column Number'),dict(text='\nWeek Index:\t'),dict(field='AVG(Week Index)'),dict(text='\nQuarter of Date:\t'),dict(field='Quarter'),dict(text='\nWeekday of Date:\t'),dict(field='ATTR(Day name)'),dict(text='\nYear of Date:\t'),dict(field='ATTR(Year)'),dict(text='\nAvg. Number of Records:\t'),dict(field='AVG(Records)'),dict(text='\nIndex Change:\t'),dict(field='AVG(Index Change)')],pane_index=0)
    e.configure_custom_tooltip(n,[dict(field='Month',bold=True),dict(text='  ·  '),dict(field='ATTR(Year)')],pane_index=1)
    e.configure_custom_label(n,[dict(field='Month',fontname='Tableau Book',bold=True,fontcolor='#111111',fontsize=9)],pane_index=1)
    ax=dict(encodings=[{'field':k,'scope':'rows','class':'0','attr':'space','type':'space','field-type':'quantitative','range-type':'fixed','min':0,'max':9,**({'synchronized':'true','fold':'true'} if k==b else {})} for k in [a,b]])
    unclutter(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,axis_style=ax,color_style={'field':'AVG(Index Change)','palette':'red_black_10_0'},label_formats=[dict(field=k,attr='display',value='false') for k in ('Column Number','Weekday','Quarter')],panes_style=[
        dict(datalabel_style={'font-family':'Tableau Book','font-size':'7','color-mode':'auto','text-align':'right','vertical-align':'center'},cell_style={'text-align':'right'}),
        dict(datalabel_style={'font-family':'Tableau Book','font-size':'9','font-weight':'bold','vertical-align':'bottom','text-align':'center','color':'#111111'})])
    def txt(chars,x,y,w,h,size,color='#171717',bold=False):
        return zone('text',x,y,w,h,runs=[dict(text=chars,font_name='Tableau Book',font_size=size,font_alignment='1',font_color=color,bold=bold)])
    zones=[text(' ',0,0,W,H,1),sheet(n,13,102,572,644),txt('Daily Change in the Dow Jones Industrial Average',1,8,456,50,14,bold=True),
        control('Pick a Year',471,6,116),zone('text',215,58,171,38,runs=[dict(parameter='Pick a Year',font_alignment='1',bold=True,font_color='#000000',font_size=14,font_name='Tableau Book')])]
    for j in range(3):
        for k,z in enumerate(['Mon','Tue','Wed','Thu','Fri']):zones.append(txt(z,6+192*j+38*k,87,46,28,9))
    zones.append(txt("Data Sourced from FRED Economic Data (Federal Reserve of St. Louis)",214,760,382,36,8,'#537DA3'))
    dashboard(e,zones)

if __name__=='__main__':build()
