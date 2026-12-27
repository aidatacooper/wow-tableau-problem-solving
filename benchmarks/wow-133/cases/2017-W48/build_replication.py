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
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH = 800,800,'Sales by place'
INPUT=0
REQUIRED_PARAMS=["Explore"]

def prepare(hp,db,target):
    rows=[]
    for scope in (False,True):
        keys='"State","City"' if scope else '"State"'
        for *dims,s,p in sql(db,'select '+keys+',sum("Sales"),sum("Profit") from @ group by '+keys):
            state=dims[0]
            rows.append((state if scope else 'All states',dims[-1],'All states' if scope else state,float(s),float(p)))
    write_model(hp,target,'Scope:t|Place:t|Navigate:t|Sales:n|Profit:n',rows)
    return sorted(set(x[0] for x in rows))

def render(e,states):
    choose(e,'Explore',states,'All states')
    f=keep(e,'Visible','[Scope]=[Parameters].[Explore]')
    dimension(e,'Scene',"IF [Scope]='All states' THEN 'Sales vs. Profit by State' ELSE 'Sales vs. Profit in '+[Scope]+'  /  Cities' END")
    dimension(e,'Tone',"IF [Profit]<-5000 THEN 'Loss' ELSEIF [Profit]<0 THEN 'Below zero' ELSEIF [Profit]<5000 THEN 'Positive' ELSEIF [Profit]<25000 THEN 'High' ELSE 'Highest' END")

    n='Sales tiles'
    for a in ['Sales','Profit']:e.set_field_format(a,'c$#,##0')
    e.add_worksheet(n)
    e.configure_chart(n,mark_type='Square',size='SUM(Sales)',detail='Navigate',label='Place',color='Tone',filters=f,tooltip=['SUM(Profit)','ATTR(Scene)'],color_map={'Loss':'#DB783C','Below zero':'#F9C887','Positive':'#B4D7E9','High':'#679FC6','Highest':'#2D608C'})
    clean(e,n,hide_axes=True,pane_mark_style={'has-stroke':'true','stroke-color':'#ffffff','mark-labels-show':'true'})
    e.configure_custom_tooltip(n,[dict(field='ATTR(Scene)'),dict(text='\n'),dict(field='Place',bold=True),dict(text='\nSales: '),dict(field='SUM(Sales)'),dict(text='   Profit: '),dict(field='SUM(Profit)')])
    e.set_worksheet_rich_title(n,[dict(text='<ATTR(Scene)>',fontsize=18,bold=True)])
    assemble(e,[control('Explore',590,5,192),text('Select a state to see cities. Select a city to return.',15,10,550,45,11),box('worksheet',13,65,774,718,name=n,show_title=True,fit='entire')])
    e.add_dashboard_action(DASH,'parameter',source_sheet=n,source_field='Navigate',target_parameter='Explore',caption='Change level')


if __name__ == '__main__':
    build()
