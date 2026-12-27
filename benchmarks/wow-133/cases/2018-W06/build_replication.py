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


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]

def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH=600,800,'region range'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    a=sql(db,'select "Segment","Category","Sub-Category","Region",sum("Sales") from @ group by 1,2,3,4')
    write_model(hp,target,'Segment:t|Category:t|Sub-Category:t|Region:t|Sales:n',a)

def render(e,info):
    e.add_hierarchy('Products',['Category','Sub-Category'])
    e.add_calculated_field('Point','[Sales]')
    n='Sales range';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['SUM(Sales)','SUM(Point)'],axis_shelf='cols',rows=['Category','Sub-Category'],
        filters=[dict(column='Segment',values=['Consumer','Corporate','Home Office'])],panes=[
        dict(axis='SUM(Sales)',mark_type='Line',path='Region',mark_style={'mark-color':'#202020','size':'0.1'}),
        dict(axis='SUM(Point)',mark_type='Circle',color='Region',mark_style={'size':'1','has-stroke':'true','stroke-color':'#1b1b1b'})])
    for f in ['Category','Sub-Category']:e.set_computed_sort(n,f,'SUM(Sales)')
    e.set_named_color_palette('Region','cyclic_10_0')
    for j,metric in enumerate(['SUM(Sales)','SUM(Point)']):
        e.configure_custom_tooltip(n,[dict(field='Category',bold=True),dict(text='  ·  '),dict(field='Sub-Category',bold=True),dict(text='\n'),dict(field='Region'),dict(text=' sales: '),dict(field=metric)],pane_index=j)
    e.set_field_format('Sales','c"$"#,##0.00');e.set_field_format('Point','c"$"#,##0.00')
    clean(e,n,hide_table_dividers=False,hide_row_field_labels=False,hide_sort_controls=False,hide_zeroline=True,
        header_formats=[dict(field='SUM(Point)',attr='display',value='false'),dict(field='Sub-Category',text_align='right',width='79'),dict(field='Category',text_align='right',width='108'),dict(scope='rows',attr='band-color',value='#f6f6f6')],
        label_formats=[dict(field='SUM(Sales)',attr='text-format',value='c"$"#,##0,K')],
        pane_formats=[dict(scope='rows',attr='band-color',value='#f6f6f6')],
        table_formats=[dict(scope='rows',attr=k,value=v) for k,v in [('band-size','1'),('band-level','1')]],
        table_dividers=[dict(scope='rows',line_pattern_only='dotted',line_visibility='on',stroke_color='#d7d7d7',div_level='2'),dict(scope='cols',line_visibility='off')],
        gridline_style={'cols':{'line_visibility':'on','stroke_color':'#e2e2e2'}},
        axis_style=dict(per_field=[dict(field='SUM(Point)',scope='cols',attr='display',value='false')]))
    def word(s,x,y,w,h,size,align='1',color='#181818',**kw):
        return box('text',x,y,w,h,runs=[dict(text=s,font_size=size,font_color=color,font_alignment=align,**kw)])
    assemble(e,[text(' ',0,0,W,H,1),word('Regional Sales Across The Product Hierarchy',2,3,596,45,18,color='#0076c6',bold=True),
        box('filter',213,49,180,104,worksheet=n,field='Segment',show_all=True),
        box('color',75,151,455,34,worksheet=n,field='Region',show_title=False,mode='horz'),
        view(n,12,187,576,418),word('#WorkoutWednesday – Week 6',11,756,277,38,9,'0'),word('Created by: @lukestanke',315,756,273,38,9,'2')])


if __name__ == '__main__':
    build()
