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

TABLE = '"Extract"."Extract"'
TEAL = '#009999'
INK = '#253444'


def query(db, fields, tail=''):
    return db.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def packed(hp, target, fields, rows):
    extract(hp, target, [(f.split(':')[0], f.split(':')[1] if ':' in f else 's')
                         for f in fields.split('|')], rows)


def param(e, name, default, values):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=values)


def control(name, x, y, w=178):
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='typein')


def dim(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


def kept(e, test):
    dim(e, 'Visible', 'IF ' + test + ' THEN "Yes" ELSE "No" END')
    return [dict(column='Visible', values=['Yes'])]


def chart(e, name, kind, **kw):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type=kind, **kw)


def style(e, name, **kw):
    opts = dict(hide_gridlines=True, hide_col_field_labels=True, hide_row_field_labels=True,
                hide_zeroline=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **{**opts, **kw})


def hide(*fields):
    return {'per_field': [dict(field=f, scope=scope, attr='display', value='false')
                          for scope, f in fields]}


def action(e, sheet_name, field, parameter, event='on-select', aggregation='attr'):
    e.add_dashboard_action(DASH, 'parameter', source_sheet=sheet_name,
                           source_field=field, target_parameter=parameter,
                           aggregation=aggregation, event_type=event)


def heading(title, width=None, size=18):
    return text(title, 14, 10, width or W-28, 48, size, TEAL)



W, H, DASH = 800, 800, 'Price detail'
WINDOWS = ['7','14','30','60','90','120','180','365','730','1000','1500','2200']


def centers():
    return [date(k//12,1+k%12,12) for k in range(2013*12+4,2019*12+3)]


def model(hp, db, target):
    data = []
    for d,o,h,l,c in query(db,'DISTINCT "Date","Open","High","Low","Close"','ORDER BY 1'):
        day = date(d.year,d.month,d.day)
        data.append((day,day.replace(day=1),day-timedelta(days=(day.weekday()+1)%7),o,h,l,c))
    packed(hp,target,'Panel|Trading:d|O:n|H:n|L:n|C:n|Endpoint',[(p,r[0],*r[3:],end) for p in ('Detail','History') for r in data for end in ('A','B')])

def render(e):
    e.add_parameter('Midpoint',datatype='string',default_value='2016-02-12',domain_type='any')
    e.add_parameter('Window',datatype='string',default_value='1000',domain_type='any')
    calc=e.add_calculated_field
    delta="DATEDIFF('day',DATE([Parameters].[Midpoint]),[Trading])"
    dim(e,'In scope',f"IF {delta}>=-INT(INT([Parameters].[Window])/2) AND {delta}<=CEILING(INT([Parameters].[Window])/2) THEN 'Y' ELSE 'N' END")
    for level in ['month','week']:
        calc(level+' count',"{ FIXED : COUNTD(IF [In scope]='Y' THEN DATETRUNC('"+level+"',[Trading]"+(", 'sunday'" if level=='week' else "")+") END) }")
    dim(e,'Unit',"IF [Panel]='History' OR [month count]>20 THEN 'Month' ELSEIF [week count]>15 THEN 'Week' ELSE 'Day' END")
    calc('Date',"CASE [Unit] WHEN 'Month' THEN DATETRUNC('month',[Trading]) WHEN 'Week' THEN DATETRUNC('week',[Trading],'sunday') ELSE [Trading] END",datatype='date',role='dimension')
    filtered=kept(e,"[Panel]='History' OR [In scope]='Y'")
    for name,agg,x in [('First day','MIN','Trading'),('Last day','MAX','Trading'),('High','MAX','H'),('Low','MIN','L')]:
        calc(name,"{ FIXED [Panel],[Date] : "+agg+"(IF [Visible]='Yes' THEN ["+x+"] END) }",**(dict(datatype='date',role='dimension') if x=='Trading' else {}))
    for n,f in [('Open','MAX(IF [Trading]=[First day] THEN [O] END)'),('Close','MAX(IF [Trading]=[Last day] THEN [C] END)'),('Selected','MAX(INT([In scope]=\'Y\'))')]:
        calc(n,'{ FIXED [Panel],[Date] : '+f+' }')
    for n,f in [('Range','[High]-[Low]'),('Body','MIN([Open],[Close])'),('Move','ABS([Close]-[Open])'),('Sessions','1')]:calc(n,f)
    dim(e,'Direction',"IF [Selected]=0 THEN 'Outside' ELSEIF [Close]>=[Open] THEN 'Up' ELSE 'Down' END")
    for name in ('Open','Close','Low','High','Body'):
        e.set_field_format(name,'c$0.00')
    for label,offset in [('Start range','-INT(INT([Parameters].[Window])/2)'),('End range','INT(CEILING(INT([Parameters].[Window])/2))')]:
        calc(label,"DATEADD('day',"+offset+",DATE([Parameters].[Midpoint]))",datatype='date',role='dimension')
    calc('Stem',"IF [Endpoint]='A' THEN [Low] ELSE [High] END")
    calc('Stick',"IF [Endpoint]='A' THEN [Open] ELSE [Close] END")
    dim(e,'Candle',"STR([Date])")
    for panel in ('Detail','History'):
        e.add_worksheet(panel)
        tip = ['MIN(Start range)','MIN(End range)','MIN(First day)','MIN(Last day)','Unit','MIN(Open)','MIN(High)','MIN(Low)','MIN(Close)','SUM(Sessions)']
        e.configure_layered_chart(panel,columns=['EXACTDATE(Date)'],rows=['MIN(Stem)','MIN(Stick)'],
            filters=filtered+[dict(column='Panel',values=[panel])],panes=[
            dict(axis='MIN(Stem)',mark_type='Line',path='Endpoint',detail='Candle',tooltip=tip,
                 mark_style={'size':'0.55','mark-color':'#c3c6c7'}),
            dict(axis='MIN(Stick)',mark_type='Line',path='Endpoint',detail='Candle',color='Direction',
                 color_map={'Up':'#303033','Down':'#f36b69','Outside':'#bec4c9'},
                 tooltip=tip,mark_style={'size':'2.0'})])
        if panel=='History':
            for limit in ['Start range','End range']:
                r=e.add_reference_line(panel,axis_field='EXACTDATE(Date)',value_field='MIN('+limit+')',scope='per-pane',formula='minimum',label_type='none')
                e.configure_reference_line_style(panel,r.split("'")[1],{'stroke-size':'2','stroke-color':'#D35C62','line-pattern-only':'dotted'})
        else:
            for idx in (0,1):
                e.configure_custom_tooltip(panel,[dict(field='MIN(First day)'),dict(text=' - '),dict(field='MIN(Last day)'),dict(text='\n'),dict(field='MIN(Open)'),dict(text=' open\n'),dict(field='MIN(Close)'),dict(text=' close\n'),dict(field='MIN(High)'),dict(text=' high\n'),dict(field='MIN(Low)'),dict(text=' low')],pane_index=idx)
        axes=hide(('rows','MIN(Stick)'))
        axes['encodings']=[dict(field='MIN(Stick)',scope='rows',type='space',attr='space',fold='true',synchronized='true',**{'class':'0'})]
        axes['encodings'].append({'field':'MIN(Stem)','scope':'rows','class':'0','type':'space','attr':'space','field-type':'quantitative','domain-expand':'false'})
        axes['per_field'].extend([dict(field='MIN(Stem)',scope='rows',attr='title',value='Price' if panel=='Detail' else ' '),dict(field='EXACTDATE(Date)',scope='cols',attr='title',value=' ')])
        e.set_field_format('Stem','c$0')
        style(e,panel,axis_style=axes,hide_gridlines=(panel=='History'))
    dashboard(e,[heading('WEEK 13: Can you create a dynamic view of historical DATA stock prices?',772,15),control('Midpoint',20,662),control('Window',232,695),
        sheet('Detail',12,60,772,474),sheet('History',12,541,772,116),
        text('#WORKOUTWEDNESDAY2019     |     WEEK 13     |     CHALLENGE BY: LUKE STANKE',35,752,730,38,9)])
if __name__ == '__main__':build()
