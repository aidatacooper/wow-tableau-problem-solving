"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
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
                latest = model(hp, db, target)
        editor = connect(target)
        render(editor, latest)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


W, H, DASH = 800, 600, 'Quarterly sales concentration'
BLUE, SLATE = '#60a4cf', '#565f6e'


def model(hp, db, target):
    sql = '''WITH totals AS (
        SELECT DATE_TRUNC('quarter', "Order Date") AS q, "Product Sub-Category", SUM("Sales") AS v
        FROM "Extract"."Extract" GROUP BY 1,2
    ), ranked AS (
        SELECT q, v, RANK() OVER (PARTITION BY q ORDER BY v DESC) AS pos FROM totals
    ) SELECT q, SUM(CASE WHEN pos<=3 THEN v END)/SUM(v), SUM(CASE WHEN pos<=5 THEN v END)/SUM(v)
      FROM ranked GROUP BY q ORDER BY q'''
    records = []
    for q, three, five in db.execute_list_query(sql):
        label = f'{q.year} Q{1 + (q.month-1)//3}'
        for band, share in [('Ranks 4–5', five-three), ('Top 3', three)]:
            records.append((label, band, share, three, five))
    extract(hp, target, [('Quarter','s'),('Band','s'),('Share','n'),('Top Three','n'),('Top Five','n')], records)
    return label, three, five


def render(e, latest):
    q, three, five = latest
    for name in ['Share','Top Three','Top Five']:
        e.set_field_format(name, 'p0.0%')
    name = 'Quarterly contributions'
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Bar', columns=['Quarter'], rows=['SUM(Share)'], color='Band',
                      color_map={'Ranks 4–5':SLATE,'Top 3':BLUE}, tooltip=['AVG(Top Three)','AVG(Top Five)'])
    e.configure_custom_tooltip(name, [dict(field='Quarter',bold=True),dict(text='   •   Share of total sales\n'),
        dict(text='Top 3 subcategories   ',fontcolor=BLUE),dict(field='AVG(Top Three)'),
        dict(text='\nTop 5 subcategories   ',fontcolor=SLATE),dict(field='AVG(Top Five)')])
    e.configure_worksheet_style(name, hide_table_dividers=True, hide_col_field_labels=True,
        pane_mark_style={'size':'1.18'},axis_style={'per_field':[dict(field='SUM(Share)',scope='rows',attr='title',value='% of Total Sales')]},
        header_formats=[dict(field='Quarter',attr='text-orientation',value='-90'),dict(height_header=60)],
        label_formats=[dict(field='Quarter',attr='text-orientation',value='-90'),dict(field='Quarter',attr='font-size',value='9'),dict(field='SUM(Share)',attr='text-format',value='p0%')])
    colored = [(f'As of {q}, the ', '#333333', False),('top 3 subcategories', BLUE, True),
               (' in each quarter accounted for ', '#333333', False),(f'{three:.1%}', BLUE, True),
               (' of\nsales, while the ', '#333333', False),('top 5', SLATE, True),(' accounted for ', '#333333', False),
               (f'{five:.1%}', SLATE, True),('.', '#333333', False)]
    dashboard(e,[zone('text',10,7,788,68,runs=[
        dict(text=line, font_size=15,font_color=color,bold=bold,font_alignment='0') for line,color,bold in colored]),
        sheet(name,6,79,788,516)])


if __name__ == '__main__':
    build()
