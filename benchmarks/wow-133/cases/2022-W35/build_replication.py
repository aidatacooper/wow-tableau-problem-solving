"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from datetime import date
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


W,H,DASH=1000,600,'Three month review'
INPUT=0
REQUIRED_PARAMS=['As of','Metric']

MEASURES=['Sales','Profit','Avg. Days to Ship']


def month_name(key):
    return date(key//12,key%12+1,1).strftime('%B %Y')


def prepare(hp,db,target):
    # The overall mean is weighted by order lines, not by the 17 displayed rows.
    q='''SELECT CAST(EXTRACT(year FROM "Order Date") AS INT)*12+
              CAST(EXTRACT(month FROM "Order Date") AS INT)-1 AS period,
              {category}, SUM("Sales"),SUM("Profit"),
              AVG((CAST("Ship Date" AS DATE)-CAST("Order Date" AS DATE))::DOUBLE PRECISION)
         FROM @ GROUP BY 1{extra}'''
    rows=sql(db,q.format(category='"Sub-Category"',extra=',2'))
    totals=sql(db,q.format(category="'Grand Total'",extra=''))
    data={(period,category):measures for period,category,*measures in rows+totals}
    subgroups=sorted({row[1] for row in rows})+['Grand Total']
    periods=sorted({r[0] for r in rows},reverse=True)
    matrix=[]
    for period in periods:
        current=month_name(period)
        months=[period-2,period-1,period]
        columns=['Sub-Category']+list(map(month_name,months))+['Latest Month Growth']
        for m,field in enumerate(MEASURES):
            for col,heading in enumerate(columns):
                matrix.append((current,field,'00',str(col),heading,'Header',heading,field,
                               heading,None,'Header',1.0))
            for row,cat in enumerate(subgroups,1):
                values=[data.get((p,cat),[None]*3)[m] for p in months]
                prev,now=values[-2:]
                diff=(now-prev)/abs(prev) if now is not None and prev not in (None,0) else None
                for col,value in enumerate([None]+values+[diff]):
                    label=cat
                    detail=cat
                    fill='Total' if cat=='Grand Total' else 'Value'
                    if col and value is None:
                        label='—'
                        detail='No comparable data'
                    elif col==4:
                        label=('▲' if value>0 else '▼' if value<0 else '•')+f'{abs(value):.0%}'
                        detail=f'{value:+.2%}     {prev:,.2f} → {now:,.2f}'
                        fill='Better' if (value<=0 if m==2 else value>=0) else 'Worse'
                    elif col:
                        label=f'{value:,.0f}'
                        detail=f'{value:,.2f}'
                    matrix.append((current,field,f'{row:02}',str(col),label,cat,columns[col],field,
                                   detail,value,fill,1.0))
    write_model(hp,target,'Selected month:t|Selected measure:t|Row code:t|Column code:t|Cell text:t|'
                'Subcategory:t|Column name:t|Metric name:t|Full value:t|Amount:n|Fill:t|Extent:n',matrix)
    return [month_name(k) for k in periods]


def render(e,months):
    choose(e,'As of',months)
    choose(e,'Metric',MEASURES)
    active=keep(e,'Chosen grid','[Selected month]=[Parameters].[As of] AND [Selected measure]=[Parameters].[Metric]')
    n='Metrics table'
    e.add_worksheet(n)
    palette={'Header':'#E9EFF4','Total':'#F2F3F5','Value':'#FFFFFF','Better':'#A3CCE9','Worse':'#FFBC79'}
    e.configure_chart(n,mark_type='Bar',columns=['Column code','MIN(Extent)'],rows=['Row code'],
        color='Fill',color_map=palette,label='Cell text',filters=active,
        axis_fixed_range={'field':'MIN(Extent)','scope':'cols','min':0,'max':1},
        tooltip=['ATTR(Subcategory)','ATTR(Column name)','ATTR(Metric name)','ATTR(Full value)'])
    e.configure_custom_tooltip(n,[dict(field='ATTR(Subcategory)',bold=True),dict(text='   |   '),
        dict(field='ATTR(Column name)'),dict(text='\n'),dict(field='ATTR(Metric name)'),
        dict(text='     '),dict(field='ATTR(Full value)',bold=True)])
    clean(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,hide_borders=True,
          header_formats=[dict(field=f,attr=a,value=v) for f in ['Row code','Column code'] for a,v in [('color','#FFFFFF'),('font-size','1'),('width','1')]],
          pane_mark_style={'size':'1.45','mark-labels-show':'true','mark-labels-cull':'false'},
          pane_datalabel_style={'text-align':'center','vertical-align':'center','font-size':'10','color':'#20272B'})
    assemble(e,[text('#WOW2022 W35' ,18,10,685,35,14,'#5C8CB5'),
                text('Performance over the last 3 months',18,46,766,38,18,bold=True),
                view(n,15,94,805,481),control('As of',833,20,159,66),
                control('Metric',833,98,159,64),
                text('LATEST MONTH GROWTH',827,192,166,52,10,'#455265',bold=True),
                text('Better',830,247,160,38,11,style={'background-color':'#A3CCE9'}),
                text('Worse',830,287,160,38,11,style={'background-color':'#FFBC79'}),
                text('Fewer shipping days count as an improvement.',832,347,158,100,10,'#526371')])

if __name__ == '__main__':
    build()
