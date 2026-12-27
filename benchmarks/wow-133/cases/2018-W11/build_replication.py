"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from hashlib import sha256
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from cwtwb import TWBEditor
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter,
                             SqlType, TableDefinition, TableName, Telemetry)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs' / 'replicated-workbook.twbx'


def inputs():
    rows = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    for row in rows:
        path = ROOT / row['file']
        if sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Locked input differs: ' + path.name)
    return [ROOT / r['file'] for r in rows]


def sql(db, query):
    table = next(t for t in db.catalog.get_table_names('Extract')
                 if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(query.replace('@', str(table)))


def write_model(hp, dest, spec, rows):
    types = {'t': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    cols = [TableDefinition.Column(k, types[t]) for k, t in
            (c.rsplit(':', 1) for c in spec.split('|'))]
    table = TableDefinition(TableName('Extract', 'Extract'), cols)
    with Connection(hp.endpoint, str(dest), CreateMode.CREATE_AND_REPLACE) as output:
        output.catalog.create_schema('Extract')
        output.catalog.create_table(table)
        with Inserter(output, table) as data:
            data.add_rows(rows)
            data.execute()


def box(kind, x, y, width, height, **fields):
    p = dict(x=round(x/W*100000), y=round(y/H*100000),
             w=round(width/W*100000), h=round(height/H*100000))
    return dict(type=kind, absolute=p, **fields)


def text(value, x, y, w, h, size=11, color='#333333', **kw):
    return box('text', x, y, w, h, text=value, font_size=size, font_color=color, **kw)


def view(name, x, y, w, h, fit='entire', **kw):
    return box('worksheet', x, y, w, h, name=name, show_title=False, fit=fit, **kw)


def assemble(e, children):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=children))
    e.set_active_dashboard(DASH)


def clean(e, name, **kw):
    options = dict(hide_col_field_labels=True, hide_row_field_labels=True,
                   hide_table_dividers=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **dict(options, **kw))


def build():
    paths = inputs()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        model_path = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(paths[INPUT])) as db:
                info = prepare(hp, db, model_path)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH=800,800,'Small multiple grids'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    items=sql(db,'''SELECT "Sub-Category",SUM("Sales") FROM @
                  WHERE "Category"='Office Supplies' GROUP BY 1 ORDER BY 2 DESC,1''')
    value=sum(x[1] for x in items)
    records=[]
    for j,(item,amt) in enumerate(items):
        share=amt/value
        dots=ceil(share*100)
        for row in range(6):
            blue=max(0,min(20,dots-(5-row)*20)) if row else 0
            records.append((f'{j//3*6+row:02}',str(j%3),item,amt,share,dots,
                f'{item} ({dots}%)' if not row else '', '●'*(20-blue) if row else '', '●'*blue))
    write_model(hp,target,'Grid row:t|Grid column:t|Product group:t|Sales:n|Share:n|'
                'Filled:i|Percent label:t|Grey marks:t|Blue marks:t',records)


def render(e,_):
    n='Sales tiles'
    e.add_worksheet(n)
    e.set_field_format('Sales','c$#,##0.00')
    e.set_field_format('Share','p0.00%')
    e.configure_chart(n,mark_type='Text',columns=['Grid column'],rows=['Grid row'],
        label='Percent label',label_extra=['Grey marks','Blue marks'],
        detail='Product group',tooltip=['MIN(Sales)','MIN(Share)'],
        label_runs=[dict(field='Percent label',fontsize=12,bold=True,fontcolor='#333333'),
                    dict(field='Grey marks',fontsize=9,fontcolor='#C6CFD7'),
                    dict(field='Blue marks',fontsize=9,fontcolor='#295C91')])
    clean(e,n,hide_axes=True,hide_gridlines=True,hide_borders=True,hide_zeroline=True,
          header_formats=[dict(field=f,attr=a,value=v) for f in ('Grid row','Grid column') for a,v in [('color','#FFFFFF'),('font-size','1'),('width','1')]],
          pane_cell_style={'text-align':'center','vertical-align':'center'})
    e.configure_custom_tooltip(n,[dict(field='Product group',bold=True),
          dict(text='\nOffice supplies sales   '),dict(field='MIN(Sales)'),
          dict(text='\nShare before rounding   '),dict(field='MIN(Share)',bold=True)])
    assemble(e,[text('Small Multiple Grids',244,12,420,50,22,'#333333',bold=True),
                text('Office supplies  /  Share of sales by sub-category',218,67,553,33,12,'#637587'),
                view(n,4,102,792,624),
                text('Each dot is one percentage point, rounded up. Read from the bottom right.',93,747,690,32,11,'#536777')])


if __name__ == '__main__':
    build()
