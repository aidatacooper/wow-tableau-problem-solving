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


def choose(e, name, values, default=None):
    values = list(values)
    e.add_parameter(name, datatype='string', domain_type='list',
                    default_value=default if default is not None else values[0], allowed_values=values)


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
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH = 520,560,'Cross highlight'
INPUT=0
REQUIRED_PARAMS=["Y Axis","X Axis","Hover row","Hover column"]

def prepare(hp,db,target):
    data=sql(db,'select "Category","Sub-Category","Segment","Region",sum("Sales") from @ group by 1,2,3,4')
    write_model(hp,target,'Family:t|Product line:t|Customer group:t|Area:t|Amount:n',[(a,b,c,d,float(s)) for a,b,c,d,s in data])

def render(e,info):
    choose(e,'Y Axis',['Sub-Category','Category'])
    choose(e,'X Axis',['Segment','Region'])
    for p in ['Hover row','Hover column']:e.add_parameter(p,datatype='string',domain_type='any',default_value='None')
    dimension(e,'Across',"""IF [Parameters].[X Axis]='Region' THEN [Area] ELSE [Customer group] END""")
    dimension(e,'Down',"""IF [Parameters].[Y Axis]='Category' THEN [Family] ELSE [Product line] END""")
    dimension(e,'Focus',"""IF [Down]=[Parameters].[Hover row] AND [Across]=[Parameters].[Hover column] THEN 'Cell' ELSEIF [Down]=[Parameters].[Hover row] OR [Across]=[Parameters].[Hover column] THEN 'Cross' ELSE 'Other' END""")
    e.set_field_format('Amount','#,##0')
    n='Orders matrix';e.add_worksheet(n)
    e.configure_chart(n,mark_type='Text',rows=['Down'],columns=['Across'],label='SUM(Amount)',color='Focus',color_map={'Cell':'#E25724','Cross':'#008578','Other':'#495468'})
    clean(e,n,pane_cell_style={'font-size':'11'})
    assemble(e,[text('CROSS-HIGHLIGHT',16,3,490,44,20),control('Y Axis',18,50,220),control('X Axis',270,50,230),view(n,12,115,496,407),text('Sales in USD   /   Hover a value to compare its row and column.',14,526,490,29,10)])
    for field,p in [('Down','Hover row'),('Across','Hover column')]:
        e.add_dashboard_action(DASH,'parameter',source_sheet=n,source_field=field,target_parameter=p,event_type='on-hover',caption='Compare '+field,clear_behavior='set-value',clear_value='s:LROOT:')


if __name__ == '__main__':
    build()
