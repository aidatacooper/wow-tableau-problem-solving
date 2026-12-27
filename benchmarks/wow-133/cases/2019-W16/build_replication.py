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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH=800,450,'busy day'
INPUT=0
REQUIRED_PARAMS=["Day"]

def prepare(hp,db,target):
    a=sql(db,'select "Order Date",count(distinct "Order ID") from @ group by 1 order by 1')
    rows=[(str(d),str((d.to_date().weekday()+1)%7+1)+' '+d.to_date().strftime('%a'),v) for d,v in a]
    from datetime import date,timedelta
    days={r[0] for r in rows}
    cursor=date.fromisoformat(min(days))
    while cursor<date.fromisoformat(max(days)):
        if str(cursor) not in days:rows.append((str(cursor),str((cursor.weekday()+1)%7+1)+' '+cursor.strftime('%a'),0))
        cursor+=timedelta(days=1)
    rows.sort()
    write_model(hp,target,'Calendar:t|Weekday:t|Orders:i',rows)
    return [r[0] for r in rows],max(r[-1] for r in rows)

def render(e,info):
    dates,peak=info
    choose(e,'Day',dates,'2018-12-18')
    e.add_calculated_field('Selected','IF [Calendar]=[Parameters].[Day] THEN [Orders] END')
    e.add_calculated_field('Baseline','{ FIXED [Weekday] : AVG([Orders]) }')
    dimension(e,'Intensity',f"IF [Orders]={peak} THEN 'as busy as it gets' ELSEIF [Orders]>={peak}*0.8 THEN 'very busy' ELSEIF [Orders]>={peak}*0.6 THEN 'pretty busy' ELSEIF [Orders]>={peak}*0.4 THEN 'busy' ELSEIF [Orders]>[Baseline] THEN 'busier than normal' ELSE 'not busy' END")
    dimension(e,'Context',"""IF [Calendar]=[Parameters].[Day] THEN 'Date '+[Calendar]+'    /    '+STR([Orders])+' orders    /    '+[Intensity]+'     •     We typically fill '+STR(ROUND([Baseline],1))+' orders on '+DATENAME('weekday',DATE([Calendar]))+'s' END""")
    heading(e,'Daily context','Context',keep(e,'Show day','[Calendar]=[Parameters].[Day]'),12,color='#B74B76')
    n='Daily orders';e.add_worksheet(n)
    a,b='AVG(Orders)','MIN(Selected)'
    e.configure_layered_chart(n,columns=['Weekday'],rows=[a,b],panes=[dict(axis=a,mark_type='Bar',mark_style={'mark-color':'#79A9F5','size':'1.2'}),dict(axis=b,mark_type='Bar',label=b,mark_style={'mark-color':'#F293B4','size':'0.54','mark-labels-show':'true'})])
    e.configure_custom_tooltip(n,[dict(field='Weekday'),dict(text='   Average orders: '),dict(field=a)])
    e.configure_custom_tooltip(n,[dict(field='Weekday'),dict(text='   Orders on selected day: '),dict(field=b)],pane_index=1)
    axes=[{'field':k,'scope':'rows','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':0,'max':peak} for k in [a,b]]
    axes[-1].update(fold='true',synchronized='true')
    clean(e,n,axis_style={'encodings':axes},header_formats=[dict(field=b,attr='display',value='false')])
    assemble(e,[text('Was it busy on…',41,5,420,65,20),control('Day',495,3,270,77),text('DAILY AVERAGE     /     SELECTED DATE IN PINK',46,83,680,39,10,'#55739B'),view(n,42,130,710,228),view('Daily context',42,369,728,61)])


if __name__ == '__main__':
    build()
