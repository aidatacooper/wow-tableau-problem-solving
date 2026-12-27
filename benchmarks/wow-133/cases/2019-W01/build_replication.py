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



W, H, DASH = 500, 600, 'Sales drill down'
CATS = ['Furniture', 'Office Supplies', 'Technology']


def model(hp, db, target):
    sales = defaultdict(float)
    for cat, sub, year, value in query(db, '''"Category", "Sub-Category",
               EXTRACT(YEAR FROM "Order Date"), "Sales"''', 'WHERE "level"=1'):
        for detail in ('', sub):
            sales[cat, detail, int(year)] += value
    rows = []
    for mask in range(8):
        for (cat, sub, year), value in sales.items():
            flag = 1 << CATS.index(cat)
            if sub and not flag & mask:
                continue
            title = '    ' + sub if sub else ('▼ ' if flag & mask else '► ') + cat
            rank = 200 - CATS.index(cat)*30 - sorted({s for c,s,y in sales if c==cat}).index(sub)
            rows.append((str(mask), str(mask ^ flag), title, cat, sub, str(year), rank,
                         'Detail' if sub else 'Total', value, f'${value:,.0f}'))
            if year==2015:
                rows.append((str(mask),str(mask ^ flag),title,cat,sub," ",rank,'Detail' if sub else 'Total',0.,title))
    packed(hp, target, 'Panel|Next|Product|Category|Item|Year|Rank:i|Level|Sales:n|Amount', rows)


def render(e):
    param(e, 'Open', '1', list(map(str,range(8))))
    filters = kept(e, '[Panel]=[Parameters].[Open]')
    e.add_calculated_field('Width','1.0')
    chart(e,'Sales','Bar',rows=['Product'],columns=['Year','MIN(Width)'],detail='Next',label='Amount',
          color='Level',color_map={'Detail':'#f8f8f8','Total':'#D8D8D8'},
          sort_field='Product',sort_descending='SUM(Rank)',filters=filters)
    style(e,'Sales',header_formats=[dict(field='Product',attr='width',value='1'),dict(field='Product',attr='color',value='#ffffff')],hide_axes=True,hide_table_dividers=True,
          pane_cell_style={'font-size':'8'},pane_datalabel_style={'text-align':'center','vertical-align':'center'},
          axis_style={'encodings':[dict(field='MIN(Width)',scope='cols',range_type='fixed',min=0,max=1,**{'class':'0'})]},
          pane_mark_style={'size':'1.52','has-stroke':'true','stroke-color':'#BBBBBB','mark-labels-show':'true'})
    dashboard(e,[heading('WEEK 1: SALES DRILL DOWN'),
          text('Click a category row to show or hide sub-categories.',14,60,468,36,11),
          sheet('Sales',9,103,482,466)])
    e.configure_custom_tooltip('Sales',[dict(field='Product',bold=True),dict(text='  •  '),dict(field='Year'),dict(text='  '),dict(field='Amount')])
    action(e,'Sales','Next','Open')

if __name__ == "__main__":
    build()
