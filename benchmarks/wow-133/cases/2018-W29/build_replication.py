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


def dimension(e, name, expression):
    e.add_calculated_field(name, expression, datatype='string', role='dimension')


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


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH = 600,600,'Category trajectories'
INPUT=1
REQUIRED_PARAMS=["Hover group"]

def prepare(hp,db,target):
    rows=[(c,d.to_date(),float(v),float(p)) for c,d,v,p in sql(db,'select "Category","Order Date","Sales","Profit" from @')]
    info=None
    write_model(hp,target,'Category:t|Ordered:d|Sales:n|Profit:n',rows)
    return info

def render(e,info):
    free(e,'Hover group','')
    dimension(e,'Vintage',"STR(YEAR([Ordered]))")
    money(e,'Sales','Profit')
    e.add_calculated_field('Trail','IF [Category]=[Parameters].[Hover group] THEN [Sales] END')
    n='Sales and profit';e.add_worksheet(n)
    palette={'Technology':'#FD716A','Office Supplies':'#EA982B','Furniture':'#6684AD'}
    e.configure_layered_chart(n,columns=['SUM(Profit)'],rows=['SUM(Trail)','SUM(Sales)'],panes=[dict(axis='SUM(Trail)',mark_type='Line',path='Vintage',color='Category',color_map=palette),dict(axis='SUM(Sales)',mark_type='Circle',detail='Vintage',color='Category',color_map=palette,mark_style={'size':'1.09'})])
    money(e,'Trail')
    clean(e,n,hide_gridlines=True,hide_zeroline=True,axis_style={'per_field':[dict(field='SUM(Trail)',scope='rows',attr='title',value='Sales'),dict(field='SUM(Sales)',scope='rows',attr='display',value='false')]},header_formats=[dict(field='SUM(Sales)',attr='display',value='false')])
    assemble(e,[text('CONNECTED SCATTER PLOT ON HOVER',11,8,580,44,14,'#333333',bold=True),view(n,9,53,582,539)])
    e.add_dashboard_action(DASH,'parameter',source_sheet=n,source_field='Category',target_parameter='Hover group',event_type='on-hover',clear_behavior='set-value',clear_value='s:LROOT:',caption='Connect years')


if __name__ == '__main__':
    build()
