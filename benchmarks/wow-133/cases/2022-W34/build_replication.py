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
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='compact')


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



W, H, DASH = 500, 500, 'Hotel occupancy'
DAYS = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat']


def model(hp, db, target):
    daily = query(db, '''"Property", "Status Date",
        SUM(CASE WHEN "Status"='Check-in' THEN 1 ELSE -1 END *
            (COALESCE("adults",0)+COALESCE("children",0)))''',
        '''WHERE "reservation_status" <> 'No-Show' GROUP BY 1,2 ORDER BY 1,2''')
    end = query(db, 'MAX("Status Date")')[0][0]
    occupied = defaultdict(int)
    groups = defaultdict(list)
    for prop, d, change in daily:
        if d == end:
            continue
        occupied[prop] += change
        weekday = (date(d.year,d.month,d.day).weekday()+1)%7
        groups[prop,weekday].append(occupied[prop])
    means = {k:sum(values)/len(values) for k,values in groups.items()}
    records = []
    for (prop, n), avg in means.items():
        level = [v for (p,_),v in means.items() if p==prop]
        position = (avg-min(level))/(max(level)-min(level))
        records.append((prop, str(n+1)+" "+DAYS[n], 7-n, avg, len(groups[prop,n]), position, f'{avg:,.0f}'))
    packed(hp,target,'Property|Weekday|Sequence:i|Occupancy:n|Days:i|Height:n|Guests',records)


def render(e):
    name = 'Guests by weekday'
    chart(e,name,'Circle',columns=['Weekday'],rows=['Property','SUM(Height)'],
          label='Guests',
          color='Property',color_map={'The Chord':'#4b79af','The Marimekko':'#ff8830','The Sankey':'#e1595b'},
          tooltip=['SUM(Occupancy)','SUM(Days)'])
    style(e,name,axis_style=hide(('rows','SUM(Height)')),
          header_formats=[dict(field='Property',attr='width',value='88')],
          pane_mark_style={'size':'0.65','mark-labels-show':'true'})
    dashboard(e,[heading('Average occupancy by weekday',size=17),
        text('Average guests   /   Each row uses its own range',14,57,470,26,10,'#78818a'),
        sheet(name,8,86,484,402)])

if __name__ == "__main__":
    build()
