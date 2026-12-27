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


def heading(e, name, field, filters, size=15, tip=None, color='#374151'):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Text', label=field, filters=filters)
    e.configure_custom_label(name, [dict(field=field, fontsize=size, bold=True, fontcolor=color)])
    clean(e, name, hide_axes=True, hide_gridlines=True, disable_tooltip=not tip,
          pane_cell_style={'font-size': str(size), 'text-align':'center'})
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


W,H,DASH=1000,800,'Monthly metrics'
INPUT=0
REQUIRED_PARAMS=['Choose Metric']

def prepare(hp,db,target):
    monthly=sql(db,'''SELECT CAST(DATE_TRUNC('month',"Order Date") AS DATE),
                      SUM("Sales"),SUM("Profit"),SUM("Quantity")
                      FROM @ GROUP BY 1 ORDER BY 1''')
    write_model(hp,target,'Month:d|Sales:n|Profit:n|Quantity:i|Period:t',
                [(m.to_date(),s,p,q,m.to_date().strftime('%B %Y')) for m,s,p,q in monthly])


def render(e,_):
    choose(e,'Choose Metric',['SALES','PROFIT','QUANTITY'])
    ref='[Parameters].[Choose Metric]'
    e.add_calculated_field('Measure',"CASE "+ref+" WHEN 'SALES' THEN [Sales] WHEN 'PROFIT' THEN [Profit] ELSE [Quantity] END",
                           default_format='n#,##0.##')
    e.add_calculated_field('Trend','[Measure]',default_format='n#,##0.##')
    dimension(e,'Vertical text',"REGEXP_REPLACE(UPPER("+ref+"), '(.)', '$1' + CHAR(10))")
    dimension(e,'Metric name',ref)
    dimension(e,'Title',ref+" + ' BY MONTH'")
    e.add_calculated_field('Dot','[Measure]')
    heading(e,'Selected metric','Title',[],15)
    heading(e,'Vertical label','Vertical text',[],11)
    e.set_field_format('Month','*yyyy')
    n='Monthly trend'
    area,line='SUM(Measure)','SUM(Trend)'
    for layer in [n]:
        e.add_worksheet(layer)
        kind='Area'
        mark='#F2F2F2'
        e.configure_layered_chart(layer,columns=['EXACTDATE(Month)'],rows=[area,line],panes=[
             dict(axis=area,mark_type=kind,tooltip=['ATTR(Period)','ATTR(Metric name)'],mark_style={'mark-color':mark,'size':'1.05'}),
             dict(axis=line,mark_type='Line',tooltip=['ATTR(Period)','ATTR(Metric name)'],mark_style={'mark-color':'#616C78','size':'1.20','mark-markers-mode':'all'}),dict(axis=line,mark_type='Circle',tooltip=['ATTR(Period)','ATTR(Metric name)'],mark_style={'size':'1.9','mark-color':'#627282'})])
        for j,m in enumerate([area,line,line]):
            e.configure_custom_tooltip(layer,[dict(field='ATTR(Period)',bold=True),dict(text='  /  '),dict(field='ATTR(Metric name)'),dict(text=':  '),dict(field=m,bold=True)],pane_index=j)
        clean(e,layer,hide_borders=True,hide_gridlines=True,background_color=None,table_formats=[dict(attr='background-color',value='#FFFFFF'),dict(attr='background-transparency',value='255')] if layer==n else [],pane_cell_style={'background-transparency':'255'} if layer==n else {},axis_style={'per_field':[dict(field=line,attr='display',scope='rows',value='false'),dict(field=area,attr='title',scope='rows',value=' '),dict(field='EXACTDATE(Month)',attr='title',scope='cols',value='MONTH OF ORDER DATE')]})
    e.set_field_format('Measure','c#,##0')
    assemble(e,[text('WORKOUT WEDNESDAY WEEK 39',110,8,780,53,26,'#333333',bold=True),
                text('VERTICAL LABEL AND 3 MARK TYPES',180,62,640,39,15,'#333333',bold=True),
                control('Choose Metric',305,103,390,65),view('Selected metric',313,161,374,40),
                text(' ',75,204,852,3,9,style={'background-color':'#202327'}),
                view('Vertical label',26,287,61,370),view(n,91,228,869,541)])


if __name__ == '__main__':
    build()
