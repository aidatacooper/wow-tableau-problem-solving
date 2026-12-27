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



W, H, DASH = 600, 600, 'Segment profit ratios'


def model(hp, db, target):
    totals = defaultdict(lambda: [0., 0.])
    for segment, cat, sales, profit in query(db, '*'):
        for scope in ['Overall'] + (['Home Office'] if segment == 'Home Office' else []):
            t = totals[cat, scope]
            t[0] += sales
            t[1] += profit
    records = []
    for (cat, scope), (sales, profit) in totals.items():
        a, b = totals[cat, 'Overall']
        ratio = profit / sales
        change = ratio / (b/a) - 1
        is_home = scope == 'Home Office'
        records.append((cat, scope, int(not is_home), ratio, change, ratio/2,
                        f'{ratio:.1%}\n{scope}', f'{change:+.0%}' if is_home else ''))
    for cat in sorted({r[0] for r in records}):
        records.append((cat,' ',-1,None,None,None,'',''))
    packed(hp, target, 'Category|Scope|Rank:i|Ratio:n|Relative:n|Middle:n|Caption|Change', records)


def render(e):
    name = 'By category'
    e.add_worksheet(name)
    for f in ('Ratio', 'Relative'):
        e.set_field_format(f, 'p0.0%')
    e.configure_layered_chart(name, columns=['Category', 'Scope'],sort_field='Scope',sort_descending='MIN(Rank)', rows=['SUM(Ratio)', 'SUM(Middle)'],
        panes=[
            dict(axis='SUM(Ratio)', mark_type='Bar', color='Scope', label='Caption',
                 color_map={'Overall':'#b8aeaa', 'Home Office':'#ff6d6b'},
                 mark_style={'size':'1.80', 'mark-labels-show':'true'}),
            dict(axis='SUM(Middle)', mark_type='Text', label='Change', tooltip=['SUM(Relative)'],
                 mark_style={'mark-color':'#ffffff','mark-labels-show':'true'})])
    style(e, name, hide_table_dividers=True, header_formats=[dict(field=f,attr='color',value='#FFFFFF') for f in ['Category','Scope']],axis_style=hide(('rows','SUM(Ratio)'),
          ('rows','SUM(Middle)'), ('cols','Scope'), ('cols','Category')))
    zones = [heading('Week 24: Can you make a side-by-side bar chart?'),
             sheet(name, 9, 65, 582, 425),
             text('WORKOUT WEDNESDAY     /     2019 W24   •   SUPERSTORE', 34, 552, 542, 31, 10)]
    for i, cat in enumerate(['Furniture', 'Office Supplies', 'Technology']):
        zones.append(text(cat, 8+194*i, 495, 151, 35, 11, '#706965'))
    dashboard(e, zones)

if __name__ == "__main__":
    build()
