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


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


W, H, DASH = 660, 650, 'Career progression'
LEVELS = ['Entry','Manager','Senior Manager','Vice President','Senior Vice President','C-Suit']


def model(hp, db, target):
    values = {(job, gender): value for gender, job, value in db.execute_list_query('SELECT * FROM '+TABLE)}
    records = []
    left = 0
    for level in LEVELS:
        width = values[level,'Total']
        for x in [left + .0001] + [j+.5 for j in range(left,left+width)] + [left+width-.0001]:
            for key, label in [('Male','Men'),('Female','Women')]:
                records.append((float(x), level, label, values[level,key]/100, width/100, 0.25,
                                key if x == 5.5 else None))
        left += width
    bounds=[round(1+579*(max(r[0] for r in records if r[1]==lev))/left) for lev in LEVELS[:-1]]
    extract(hp, target, [('Position','n'),('Level','s'),('Gender','s'),('Share','n'),('Width','n'),
                         ('Parity','n'),('Legend','s')], records)


    return bounds

def render(e, bounds):
    name = 'Representation'
    e.add_worksheet(name)
    e.add_calculated_field('Position axis','[Position]',datatype='real',role='dimension',field_type='quantitative')
    for f in ('Share','Width','Parity'):
        e.set_field_format(f, 'p0%')
    e.add_calculated_field('Job name',"CASE [Level] WHEN 'C-Suit' THEN 'C-Level' WHEN 'Entry' THEN 'Entry Level' ELSE [Level] END",datatype='string',role='dimension',field_type='nominal')
    e.configure_chart(name, mark_type='Area', columns=['Position axis'], rows=['SUM(Share)'],
                      color='Gender', color_map={'Men':'#31afbf','Women':'#d96374'},
                      label='ATTR(Legend)', tooltip=['Level','AVG(Width)','AVG(Parity)'])
    e.configure_custom_tooltip(name,[dict(field='ATTR(Level)',bold=True),dict(text=' positions make up '),dict(field='AVG(Width)'),dict(text=' of jobs\n'),dict(field='Gender'),dict(text=' make up '),dict(field='SUM(Share)',bold=True),dict(text=' of '),dict(field='ATTR(Level)'),dict(text=' jobs')])
    ref = e.add_reference_line(name,axis_field='SUM(Share)',value_field='AVG(Parity)',
                               label_type='none',tooltip='Equal representation')
    e.configure_reference_line_style(name,ref.split("'")[1],{'stroke-color':'#FFFFFF','stroke-size':'1'})
    unclutter(e, name, axis_style={'encodings':[dict(field='Position axis',scope='cols',range_type='fixed',min=0,max=101,**{'class':'0'}),dict(field='SUM(Share)',scope='rows',range_type='fixed',min=0,max=1,**{'class':'0'})]},hide_axes=True, hide_gridlines=True, hide_zeroline=True,
              pane_mark_style={'mark-transparency':'255','mark-labels-show':'true','mark-labels-mode':'all'})
    dashboard(e,[text('The percentage of women declines sharply at higher job titles',8,2,644,39,14),
                 sheet(name,8,48,574,540),*[zone('text',x,49,2,539,text=' ',style={'background-color':'#FFFFFF'}) for x in bounds], text('Equal\nproportions',580,286,80,66,8),
                 text('Less\nequality\n↓',580,404,80,115,10),
                 text('Entry Level',64,590,172,39,9),text('Manager',310,590,134,39,9),
                 text('Snr\nManager',458,590,66,54,8),text('VP',525,592,45,29,8),
                 text('SVP',540,618,50,29,8),text('C-Level',573,590,77,34,8)])
if __name__=='__main__':build()
