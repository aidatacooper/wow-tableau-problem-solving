"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
from hashlib import sha256
from math import log10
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


W,H,DASH=800,600,'Benford indicators'
INPUT=0
REQUIRED_PARAMS=['Choose a Metric']

FIELDS = ['Birth Rate','CO2 Emissions','Energy Usage','GDP','Health Exp/Capita',
          'Infant Mortality Rate','Population Total','Tourism Inbound']


def prepare(hp,db,target):
    rows=[]
    for field in FIELDS:
        metric=field.replace('Population Total','Population')
        scale=100 if field.endswith('Rate') else 1
        # The reference uses whole percentage points for both rate measures.
        by_digit=Counter()
        for country,value in sql(db,f'''select "Country","{field}" from @
                   where extract(year from "Year")=2010 and "{field}">0'''):
            whole=round(value*scale,9)
            if whole>=1:
                by_digit[int(str(int(whole))[0])]+=1
        total=sum(by_digit.values())
        question='Does '+metric.lower()+' fit Benford’s Law?'
        for k in range(1,10):
            theoretical=log10(1+1/k)
            rows.append((metric,str(k),by_digit[k],total,by_digit[k]/total,
                         theoretical*.8,theoretical,theoretical*1.2,question))
    write_model(hp,target,'Metric:t|Digit:t|Count:i|Country count:i|Share:n|Low:n|Expected:n|High:n|Question:t',rows)
    return [f.replace('Population Total','Population') for f in FIELDS]


def render(e,metrics):
    choose(e,'Choose a Metric',metrics,'Population')
    current=keep(e,'Metric filter','[Metric]=[Parameters].[Choose a Metric]')
    dimension(e,'Metric title','LOWER([Metric])')
    e.add_worksheet('Question title')
    e.configure_chart('Question title',mark_type='Text',label='Metric title',filters=current,label_runs=[dict(text='Does ',fontsize=18),dict(field='Metric title',fontsize=18,fontcolor='#C62D30'),dict(text=' fit Benford’s Law?',fontsize=18)])
    clean(e,'Question title',disable_tooltip=True,pane_cell_style={'text-align':'left'})
    n='Leading digits'
    for field in ['Share','Low','Expected','High']:
        e.set_field_format(field,'p0.0%')
    e.add_worksheet(n)
    e.add_calculated_field('Inside','MAX(0.008,[Share]-0.014)')
    e.configure_layered_chart(n,columns=['Digit'],rows=['AVG(Share)','MIN(Inside)'],filters=current,panes=[
       dict(axis='AVG(Share)',mark_type='Bar',tooltip=['MIN(Low)','MIN(Expected)','MAX(High)'],mark_style={'mark-color':'#C62D30','size':'1.64','mark-labels-show':'false'}),
       dict(axis='MIN(Inside)',mark_type='Text',label='AVG(Share)',mark_style={'mark-color':'#FFFFFF','mark-labels-show':'true','mark-labels-cull':'false'})])
    for lower,upper,color,formula in [('MIN(Low)','MIN(Expected)','#A7C5FC','min'),
                                       ('MIN(Expected)','MAX(High)','#6095FF','max')]:
        e.add_reference_band(n,axis_field='AVG(Share)',lower_field=lower,upper_field=upper,
                             lower_formula='min',upper_formula=formula,scope='per-cell',fill_color=color)
    e.configure_custom_label(n,[dict(field='AVG(Share)',fontsize=10,bold=True,fontcolor='#FFFFFF')],pane_index=1)
    clean(e,n,header_formats=[dict(field='MIN(Inside)',attr='display',value='false')],disable_tooltip=True,hide_gridlines=True,hide_zeroline=True,
          axis_style={'per_field':[dict(field='AVG(Share)',scope='rows',attr='title',value='% of Countries')]},

          pane_datalabel_style={'font-size':'10','font-weight':'bold','color':'#FFFFFF',
                                'vertical-align':'center','text-align':'center'})
    assemble(e,[view('Question title',8,5,545,44),
                text('Bar length represent the % of countries that start with each digit',5,45,587,26,10,'#333333'),
                text('Shading indicates the probability of encountering a number starting with a digit',5,71,593,27,9),
                text('■  80–100% of probability',10,98,200,25,10,'#749CE5'),
                text('■  100–120% of probability',217,98,277,25,10,'#326DE2'),
                control('Choose a Metric',601,4,194,181,'list'),
                view(n,9,188,777,362),
                text('Benford’s law describes how frequently each leading digit occurs in real-world data.  /  World Indicators 2010',12,553,772,39,10,'#657585')])


if __name__ == '__main__':
    build()
