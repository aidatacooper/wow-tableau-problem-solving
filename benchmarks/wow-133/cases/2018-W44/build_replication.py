"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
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


def keep(e, name, expression):
    dimension(e, name, "IF " + expression + " THEN 'Keep' ELSE 'Skip' END")
    return [dict(column=name, values=['Keep'])]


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


W,H,DASH = 1200,800,'Monthly sales drilldown'
INPUT=0
REQUIRED_PARAMS=["Region","Branch"]

def prepare(hp,db,target):
    a=sql(db,'select "Order Date","Region","Category","Sub-Category","Product Name","Sales" from @')
    sums=defaultdict(float)
    for d,r,c,b,p,s in a:sums[d.to_date().strftime('%Y-%m'),r,c,b,p]+=float(s)
    rows=[(m,r,c,b,p,v) for (m,r,c,b,p),v in sums.items()]
    write_model(hp,target,'Period:t|Market:t|Family:t|Line:t|Item:t|Sales:n',rows)
    return [sorted(set(v[j] for v in rows)) for j in range(4)]

def render(e,meta):
    months,regions,cats,subs=meta
    e.add_set('Selected months','Period',members=[])
    choose(e,'Region',['All regions']+regions)
    choose(e,'Branch',['All products']+cats+subs)
    market="[Parameters].[Region]='All regions' OR [Market]=[Parameters].[Region]"
    e.add_calculated_field('Any month','{ FIXED : MAX(IF [Selected months] THEN 1 ELSE 0 END) }')
    period='[Any month]=0 OR [Selected months]'
    root="[Parameters].[Branch]='All products'"
    cat="[Family]=[Parameters].[Branch]"
    f=keep(e,'Selected market','('+market+') AND ('+period+')')
    active=keep(e,'Selected items','('+market+') AND ('+period+') AND ('+root+' OR '+cat+' OR [Line]=[Parameters].[Branch])')
    dimension(e,'Tile',"IF "+root+" THEN [Family] ELSEIF "+cat+" THEN [Line] ELSE [Item] END")
    dimension(e,'Go to',"IF "+root+" THEN [Family] ELSEIF "+cat+" THEN [Line] ELSE 'All products' END")
    dimension(e,'Chosen',"IF [Selected months] THEN 'Selected' ELSE 'Monthly' END")
    e.set_field_format('Sales','c$#,##0')
    e.add_calculated_field('Sales month',"DATE([Period]+'-01')",datatype='date',role='dimension')
    e.set_field_format('Sales month','*mmm yyyy')
    n='Monthly trend';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['EXACTDATE(Sales month)'],rows=['SUM(Sales)'],filters=f,panes=[dict(axis='SUM(Sales)',mark_type='Line',path='Period',tooltip=['ATTR(Chosen)'])])
    e.configure_custom_tooltip(n,[dict(field='Period',bold=True),dict(text='   Sales  '),dict(field='SUM(Sales)')])
    clean(e,n,hide_gridlines=True,axis_style={'per_field':[dict(field='EXACTDATE(Sales month)',scope='cols',attr='title',value=' '),dict(field='SUM(Sales)',scope='rows',attr='title',value=' ')]},pane_mark_style={'mark-color':'#202020','size':'1.3'})
    e.add_calculated_field('Tile hint',"IF [Go to]='All products' THEN 'Return to categories' ELSE 'Explore '+[Tile] END",datatype='string',role='dimension')
    t='Product explorer';e.add_worksheet(t)
    e.configure_chart(t,mark_type='Square',size='SUM(Sales)',color='Family',label='Tile',detail='Go to',filters=active,color_map={'Furniture':'#4F80A8','Office Supplies':'#FFA54F','Technology':'#75B96B'},tooltip=['SUM(Sales)','ATTR(Tile hint)'])
    e.configure_custom_tooltip(t,[dict(field='ATTR(Tile hint)',bold=True),dict(text='  /  '),dict(field='Tile'),dict(text='   Sales  '),dict(field='SUM(Sales)')])
    e.configure_custom_label(t,[dict(field='SUM(Sales)',bold=True,fontsize=11),dict(text='\n'),dict(field='Tile',fontsize=10)])
    clean(e,t,pane_mark_style={'has-stroke':'true','stroke-color':'#FFFFFF','mark-labels-show':'true'})
    assemble(e,[text('READY, SET: LET’S DRILL DOWN ON SALES!',12,7,550,53,19,'#252525',bold=True),control('Region',600,5,170),control('Branch',810,5,368),text('MONTHLY SALES     /     CLICK OR DRAG ON DATA POINTS TO DRILL DOWN',12,71,700,30,10),view(n,12,109,1170,230),text('CONTRIBUTION TO SALES     /     CLICK A TILE FOR CATEGORY → SUB-CATEGORY → PRODUCT',22,338,1150,39,13),view(t,18,390,1164,395)])
    e.add_dashboard_set_action(DASH,n,'Selected months',event_type='on-select',caption='Filter months',clear_option='exclude-all',single_select=False,selection_mode='assign')
    for name,field,param in [(t,'Go to','Branch')]:
        e.add_dashboard_action(DASH,'parameter',source_sheet=name,source_field=field,target_parameter=param,caption='Select '+param)


if __name__ == '__main__':
    build()
