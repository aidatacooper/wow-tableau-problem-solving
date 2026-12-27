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


def heading(e, name, field, filters, size=15, tip=None, color='#374151'):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Text', label=field, filters=filters)
    e.configure_custom_label(name, [dict(field=field, fontsize=size, bold=True, fontcolor=color)])
    clean(e, name, hide_axes=True, hide_gridlines=True, disable_tooltip=not tip,
          pane_cell_style={'font-size': str(size), 'text-align':'left'})
    if tip:
        e.configure_custom_tooltip(name, tip)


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
def chart(e,n,kind,x=None,y=None,**kw):
    e.add_worksheet(n)
    e.configure_chart(n,mark_type=kind,columns=x or [],rows=y or [],**kw)
    clean(e,n,hide_gridlines=True)
    return n


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')

def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)


W,H,DASH=1000,800,'quarter'
INPUT=0
REQUIRED_PARAMS=["Customer","Metric"]

def prepare(hp,db,target):
    g=defaultdict(lambda:[0.,0.])
    for d,c,v,p in sql(db,'select "Order Date","Customer Name","Sales","Profit" from @'):
        q=str(d.year)+' Q'+str((d.month-1)//3+1);z=g[c,q];z[0]+=v;z[1]+=p
    names=sorted({c for c,q in g});quarters=sorted({q for c,q in g})
    rows=[(c,q,m,g[c,q][j]) for c in names for q in quarters for j,m in enumerate(['Sales','Profit'])]
    write_model(hp,target,'Name:t|Quarter:t|Measure:t|Value:n',rows)
    return names

def render(e,info):
    choose(e,'Customer',['All']+info);choose(e,'Metric',['Sales','Profit'])
    dimension(e,'Title',"[Parameters].[Metric]+' by quarter  /  '+[Parameters].[Customer]")
    heading(e,'Selected customer','Title',[],15)
    pal={'Sales':'#4DBBD5','Profit':'#50AD79'}
    e.set_datasource_color_palette('Measure',pal)
    money(e,'Value')
    f=keep(e,'Selection',"([Parameters].[Customer]='All' OR [Name]=[Parameters].[Customer]) AND [Measure]=[Parameters].[Metric]")
    chart(e,'Quarters','Bar',['Quarter'],['SUM(Value)'],color='Measure',color_map=pal,label='SUM(Value)',filters=f)
    chart(e,'Customers','Bar',['Measure','SUM(Value)'],['Name'],sort_field='Name',sort_descending='SUM(Value)',color='Measure',color_map=pal,label='SUM(Value)')
    for page in ['Customers','Quarters']:
        clean(e,page,hide_gridlines=True,pane_mark_style={'mark-labels-show':'true','size':'0.84'})
    assemble(e,[view('Selected customer',20,8,468,73),control('Customer',490,8,290,78),control('Metric',785,8,192,78),view('Quarters',18,93,962,268),text('Select a customer bar to change the metric and retain all quarters',19,367,950,46,13),view('Customers',15,420,970,366,'width')])
    for k,t in [('Name','Customer'),('Measure','Metric')]:route(e,'Customers',k,t)


if __name__ == '__main__':
    build()
