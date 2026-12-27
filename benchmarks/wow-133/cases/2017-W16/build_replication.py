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


def sync(first, second, shelf='rows'):
    return dict(encodings=[dict(field=second, scope=shelf, synchronized='true',
                                fold='true', **{'class':'0'})],
                per_field=[dict(field=second, scope=shelf, attr='display', value='false')])


W, H, DASH = 1000, 760, 'Bollinger bands'
LINES = {'Close':'#4a7eb6','High':'#adb6bc','Mean':'#a2acb0','Low':'#adb6bc'}


def model(hp, db, target):
    from statistics import mean, stdev
    prices = defaultdict(list)
    for price, dt in db.execute_list_query(f'SELECT * FROM {TABLE} ORDER BY "Date"'):
        day = date(dt.year,dt.month,dt.day)
        sunday = day - timedelta(days=(day.weekday()+1)%7)
        prices['Daily',day].append(price)
        prices['Weekly',sunday].append(price)
    def series():
        for grain in ('Daily','Weekly'):
            history = [];prev={}
            for key in sorted(k for k in prices if k[0]==grain):
                close = mean(prices[key])
                history.append(close)
                for window in range(1,51):
                    sample = history[-window-1:]
                    middle = mean(sample)
                    sigma = stdev(sample) if len(sample)>1 else None
                    for label in LINES:
                        yield grain,key[1],window,label,close,middle,sigma,'',None,None,None
                    if window in prev:
                        for dt,x,mu,sd in [prev[window],(key[1],close,middle,sigma)]:
                            yield grain,dt,window,'Close',x,mu,sd,str(key[1]),close,middle,sigma
                    prev[window]=(key[1],close,middle,sigma)
    extract(hp,target,[('Period','s'),('Trading date','d'),('Window','i'),('Curve','s'),
                       ('Close','n'),('Mean','n'),('Sigma','n'),('Segment','s'),('End close','n'),('End mean','n'),('End sd','n')], series())


def render(e, _):
    select(e,'Frequency',['Daily','Weekly'],'Weekly')
    for name, default, maximum in [('Lookback','20','50'),('Deviations','2','4')]:
        e.add_parameter(name,datatype='integer',default_value=default,
                        domain_type='list',allowed_values=[str(n) for n in range(1,int(maximum)+1)])
    filters = gate(e,'Selection','[Period]=[Parameters].[Frequency] AND [Window]=[Parameters].[Lookback]')
    for metric, op in [('Upper','+'),('Lower','-')]:
        e.add_calculated_field(metric,f'[Mean] {op} [Sigma]*[Parameters].[Deviations]',default_format='c$0.00')
    e.add_calculated_field('Price','CASE [Curve] WHEN "High" THEN [Upper] WHEN "Low" THEN [Lower] WHEN "Mean" THEN [Mean] ELSE [Close] END',default_format='c$0.00')
    e.add_calculated_field('Breakout','IF [Segment]<>\'\' AND ABS([End close]-[End mean])>[End sd]*[Parameters].[Deviations] THEN [Close] END',default_format='c$0.00')
    e.add_calculated_field('Signal','IF [Close]<=[Lower] THEN "BUY" ELSEIF [Close]>=[Mean] THEN "SELL" ELSE "HOLD" END',datatype='string',role='dimension')
    for f in ['Close','Mean']:
        e.set_field_format(f,'c$0.00')
    e.set_field_format('Trading date','*mmm d, yyyy')
    name = 'Historical closing prices'
    e.add_worksheet(name)
    e.add_calculated_field('Date caption','STR(DATE([Trading date]))',datatype='string',role='dimension')
    e.add_calculated_field('Stroke','IF [Curve]="Close" AND ([Close]>[Upper] OR [Close]<[Lower]) THEN "Outside" ELSE [Curve] END',datatype='string',role='dimension')
    tips=['ATTR(Date caption)' ,'AVG(Close)' ,'AVG(Upper)','AVG(Mean)','AVG(Lower)','ATTR(Signal)']
    e.configure_layered_chart(name,columns=['EXACTDATE(Trading date)'], rows=['AVG(Price)','AVG(Breakout)'],
        filters=filters, panes=[
        dict(axis='AVG(Price)',mark_type='Line',color='Curve',color_map=LINES,tooltip=tips,
             mark_style={'size':'0.94'}),
        dict(axis='AVG(Breakout)',mark_type='Line',detail='Segment',tooltip=tips,
             mark_style={'size':'1.25','mark-color':'#dd4a42'})])
    for index in (0,1):
        e.configure_custom_tooltip(name,[dict(field='ATTR(Date caption)',bold=True),
            dict(text='  /  Signal: '),dict(field='ATTR(Signal)',bold=True),dict(text='\nClose     '),dict(field='AVG(Close)'),
            dict(text='\nUpper    '),dict(field='AVG(Upper)'),dict(text='\nMean     '),dict(field='AVG(Mean)'),
            dict(text='\nLower    '),dict(field='AVG(Lower)')],pane_index=index)
    unclutter(e,name,axis_style=sync('AVG(Price)','AVG(Breakout)'))
    dashboard(e,[text('When should I have bought or sold Tableau shares?',17,6,940,49,19),
                 control('Frequency',21,58,266),control('Lookback',342,58,264),control('Deviations',674,58,275),
                 sheet(name,11,131,978,561),
                 text('Red lines: closes outside the bands    •    Blue: close     /     Grey: moving average and bands     /     Red: outside the bands',15,707,966,41,11)])


if __name__ == "__main__":
    build()
