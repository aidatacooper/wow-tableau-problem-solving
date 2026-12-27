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


from bisect import bisect_left
from calendar import monthrange
W,H,DASH=700,600,'Last full periods vs previous year'


def month_back(day,n):
    y,m=divmod(day.year*12+day.month-1-n,12)
    return date(y,m+1,min(day.day,monthrange(y,m+1)[1]))


def model(hp,db,target):
    by_sub=defaultdict(list)
    for sub,d,amt in query(db,'SELECT "Sub-Category","Order Date",SUM("Sales") FROM @table GROUP BY 1,2 ORDER BY 2'):
        by_sub[sub].append((date(d.year,d.month,d.day),amt))
    cache={}
    for sub,pairs in by_sub.items():
        days=[]
        cumulative=[0.]
        for dt,sale in pairs:
            days.append(dt)
            cumulative.append(cumulative[-1]+sale)
        cache[sub]=(days,cumulative)
    def total(sub,a,b):
        days,sums=cache[sub]
        return sums[bisect_left(days,b+timedelta(days=1))]-sums[bisect_left(days,a)]
    groups=defaultdict(list)
    day=timedelta(days=1)
    for offset in range(365):
        ref=date(2017,1,1)+offset*day
        tomorrow=ref+day
        groups['Day',tomorrow].append(ref)
        groups['Week',tomorrow-((tomorrow.weekday()+1)%7)*day].append(ref)
        groups['Month',tomorrow.replace(day=1)].append(ref)
    rows=[]
    for (unit,stop),active in groups.items():
        end=stop-day
        for n in range(1,13):
            first=month_back(stop,n) if unit=='Month' else stop-n*(7 if unit=='Week' else 1)*day
            label=f'{first:%d-%B %Y} – {end:%d-%B %Y}'
            for sub in by_sub:
                now=round(total(sub,first,end),6)
                previous=round(total(sub,month_back(first,12),month_back(end,12)),6)
                delta=now-previous
                rows.append((active[0],active[-1],unit,n,label,sub,now,previous,abs(delta),'▲' if delta>0 else '','▼' if delta<0 else ''))
    # Rank within a comparison window. Alphabetical ties remain stable when all sales are zero.
    ordered=defaultdict(list)
    for row in rows:ordered[row[:4]].append(row)
    rows=[row+(i,) for series in ordered.values() for i,row in enumerate(sorted(series,key=lambda item:(-item[6],item[5])),1)]
    extract(hp,target,[('From','d'),('Through','d'),('Unit','s'),('Periods','i'),('Window','s'),('Sub-Category','s'),
        ('Sales','n'),('Prior','n'),('Gap','n'),('Up','s'),('Down','s'),('Position','i')],rows)


def render(e):
    e.add_parameter('Select End Date',datatype='date',default_value='#2017-06-28#',domain_type='range',
                    min_value='#2017-01-01#',max_value='#2017-12-31#',period_type='day')
    parameter(e,'Select Period Type',['Day','Week','Month'],'Month')
    parameter(e,'Select Number of Periods',range(1,13),6,'integer')
    keep=select(e,'[From]<=[Parameters].[Select End Date] AND [Through]>=[Parameters].[Select End Date] AND [Unit]=[Parameters].[Select Period Type] AND [Periods]=[Parameters].[Select Number of Periods]')
    for name in ('Sales','Prior','Gap'):
        e.set_field_format(name,'c$#,##0')
    string(e,'Heading',"'Sales For The Last Full '+STR([Periods])+' '+[Unit]+IF [Periods]=1 THEN '' ELSE 's' END+' vs. Same Time Previous Year'")
    e.add_worksheet('Sales comparison')
    e.configure_chart('Sales comparison',mark_type='Bar',columns=['SUM(Sales)'],rows=['Sub-Category'],
        filters=keep,tooltip=['MIN(Position)','SUM(Prior)','ATTR(Window)','ATTR(Heading)'],
        label='SUM(Sales)',label_extra=['Up','Down','SUM(Gap)'],
        label_runs=[dict(field='SUM(Sales)',fontsize='10'),dict(text='  |  ',fontsize=8,fontcolor='#BAC4D0'),dict(field='Up',fontcolor='#4e79a7',fontsize='8'),
                    dict(field='Down',fontcolor='#dc4725',fontsize='8'),dict(field='SUM(Gap)',fontsize='8')])
    n='Sales comparison'
    e.set_computed_sort(n,'Sub-Category','MIN(Position)',direction='ASC')
    e.configure_custom_tooltip(n,[dict(field='Sub-Category',bold=True),dict(text='\n'),dict(field='ATTR(Window)'),dict(text='\nSales: $'),dict(field='SUM(Sales)'),dict(text='  /  Prior year: $'),dict(field='SUM(Prior)')])
    e.set_worksheet_rich_title(n,[dict(text='<ATTR(Heading)>',bold=True,fontalignment=1,fontsize=14,fontcolor='#293645'),
        dict(text='\nSales for: <ATTR(Window)>',fontalignment=1,fontsize=11,fontcolor='#344657')])
    clean(e,n,pane_cell_style={'vertical-align':'center'},pane_datalabel_style={'vertical-align':'center','font-size':'8'},header_formats=[dict(field='Sub-Category',attr='width',value='85')],pane_mark_style={'size':'1.52','mark-color':'#4e79a7','mark-labels-show':'true','mark-labels-cull':'false'},axis_style={'per_field':[dict(field='SUM(Sales)',scope='cols',attr='display',value='false')]})
    zones=[dict(type='container',direction='horizontal',fixed_size=63,children=[dict(type='paramctrl',parameter=k,mode='slider',style={'margin':'3'}) for k in ('Select End Date','Select Period Type','Select Number of Periods')]),
           dict(type='worksheet',name=n,fit='entire',show_title=True)]
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',style={'margin':'7'},children=zones))
    e.set_active_dashboard(DASH)
if __name__=='__main__':build()
