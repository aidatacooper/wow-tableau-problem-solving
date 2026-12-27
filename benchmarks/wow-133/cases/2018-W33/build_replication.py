"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from hashlib import sha256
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


def control(name, x, y, w, h=60, mode='compact'):
    return box('paramctrl', x, y, w, h, parameter=name, mode=mode)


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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH=800,800,'customer share'
INPUT=0
REQUIRED_PARAMS=["Target"]

def prepare(hp,db,target):
    a=sql(db,'select "Customer ID",sum("Sales") from @ group by 1 order by 2 desc,1')
    t=sum(v for c,v in a);s=0;rows=[]
    for i,(c,v) in enumerate(a,1):
        rows.append((c,i,len(a),i/len(a),float(s/t),float((s+v)/t)))
        s+=v
    write_model(hp,target,'Customer:t|Reached:i|Total:i|Customers:n|Before:n|Sales:n',rows)

def render(e,info):
    e.add_parameter('Target',datatype='real',domain_type='range',min_value='0.1',max_value='0.9',granularity='0.1',default_value='0.8',default_format='p0.0%')
    for k,x in [('Point','Sales'),('Position','Customers')]:
        e.add_calculated_field(k,'IF [Before]<[Parameters].[Target] AND [Sales]>=[Parameters].[Target] THEN ['+x+'] END')
    for k in ['Point','Sales','Customers','Position']:e.set_field_format(k,'p0.0%')
    n='Sales Pareto';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['MIN(Customers)'],rows=['MIN(Sales)','MIN(Point)'],panes=[dict(axis='MIN(Sales)',mark_type='Area',path='Customer',tooltip=['MIN(Position)','MIN(Point)'],mark_style={'mark-color':'#DFDFDF'}),dict(axis='MIN(Point)',mark_type='Circle',detail='Customer',tooltip=['MIN(Reached)','MIN(Total)'],mark_style={'mark-color':'#484848','size':'1.4'})])
    for a,v in [('Customers','Position'),('Sales','Point')]:e.add_reference_line(n,axis_field='MIN('+a+')',value_field='MIN('+v+')',scope='per-table',formula='min',label_type='none')
    e.configure_custom_tooltip(n,[dict(field='MIN(Sales)',bold=True),dict(text=' of sales by '),dict(field='MIN(Customers)'),dict(text=' of customers')],pane_index=0)
    e.configure_custom_tooltip(n,[dict(field='MIN(Point)',bold=True),dict(text=' of sales made by '),dict(field='MIN(Customers)'),dict(text=' of customers\n('),dict(field='MIN(Reached)'),dict(text=' customers out of '),dict(field='MIN(Total)'),dict(text=')')],pane_index=1)
    clean(e,n,axis_style=dict(per_field=[dict(field='MIN(Sales)',attr='title',scope='rows',value='% Sales'),dict(field='MIN(Customers)',attr='title',scope='cols',value='% Customers'),dict(field='MIN(Point)',attr='display',scope='rows',value='false')]),hide_gridlines=True,header_formats=[dict(field='MIN(Point)',attr='display',value='false')])
    e.add_calculated_field('Title',"'What percentage of customers make up at least '+STR(INT(ROUND(100*[Parameters].[Target])))+'.0% of sales?'",datatype='string',role='dimension')
    e.add_worksheet('Question')
    e.configure_chart('Question',mark_type='Text',label='Title')
    clean(e,'Question',disable_tooltip=True,pane_cell_style={'font-size':'14','text-align':'center'})
    assemble(e,[view('Question',23,15,754,60),text('Select sales percentage',52,99,260,40,12),control('Target',330,85,350,72,'slider'),view(n,34,169,732,595)])


if __name__ == '__main__':
    build()
