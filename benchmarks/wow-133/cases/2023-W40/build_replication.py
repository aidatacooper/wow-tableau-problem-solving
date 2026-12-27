"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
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


W,H,DASH = 1200,800,'New product sales'
INPUT=0
REQUIRED_PARAMS=["Sales month"]

def prepare(hp,db,target):
    records=sql(db,'select "Order Date","Segment","Category","Sub-Category","Product Name","Sales" from @')
    active={(d.year,d.month,c,b,p) for d,s,c,b,p,v in records}
    a=defaultdict(float)
    print('Zero sales rows',sum(float(v)==0 for d,s,c,b,p,v in records))
    for d,s,c,b,p,v in records:
        if (d.year-1,d.month,c,b,p) not in active:
            a[d.month,str(d.year),s,c]+=float(v)
    write_model(hp,target,'Period:t|Sales year:t|Segment:t|Category:t|Revenue:n',[(date(2023,m,1).strftime('%m %B'),y,s,c,v) for (m,y,s,c),v in a.items()])

def render(e,info):
    choose(e,'Sales month',['Previous month']+[date(2023,m,1).strftime('%m %B') for m in range(1,13)],'Previous month')
    f=keep(e,'Include',"[Period]=IF [Parameters].[Sales month]='Previous month' THEN RIGHT('00'+STR(MONTH(DATEADD('month',-1,TODAY()))),2)+' '+SPLIT([Period],' ',2) ELSE [Parameters].[Sales month] END")
    n='New items';e.add_worksheet(n);e.set_field_format('Revenue','c$#,##0')
    e.add_calculated_field('Share','[Revenue] / { FIXED [Period],[Sales year],[Segment] : SUM([Revenue]) }',default_format='p0.0%')
    split=[]
    for field,fmt in [('Revenue','c$#,##0'),('Share','p0.0%')]:
        for suffix,op in [(' white','='),(' dark','<>')]:
            e.add_calculated_field(field+suffix,"IF [Category]"+op+"'Furniture' THEN ["+field+"] END",default_format=fmt)
            split.append('SUM('+field+suffix+')')
    e.configure_chart(n,mark_type='Bar',columns=['Segment','Sales year'],rows=['SUM(Share)'],color='Category',label='SUM(Revenue)',tooltip=['ATTR(Period)']+split,filters=f,color_map={'Furniture':'#056571','Office Supplies':'#CCDFCB','Technology':'#FF6A5C'})
    e.configure_custom_label(n,[dict(field=split[0],fontsize=9,fontcolor='#FFFFFF'),dict(field=split[1],fontsize=9,fontcolor='#222222'),dict(text='\n'),dict(field=split[2],fontsize=8,fontcolor='#FFFFFF'),dict(field=split[3],fontsize=8,fontcolor='#222222')])
    e.configure_custom_tooltip(n,[dict(field='Segment',bold=True),dict(text='  /  '),dict(field='Category'),dict(text='  /  '),dict(field='Sales year'),dict(text='  /  '),dict(field='ATTR(Period)'),dict(text='   New product sales (USD): '),dict(field='SUM(Revenue)'),dict(text='   Share: '),dict(field='SUM(Share)')])
    clean(e,n,pane_datalabel_style={'text-align':'center','vertical-align':'center'},axis_style={'per_field':[dict(field='SUM(Share)',scope='rows',attr='title',value='% of Total New Product Sales')],'encodings':[{'field':'SUM(Share)','scope':'rows','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':0,'max':1}]},pane_mark_style={'size':'1.62','mark-labels-show':'true'})
    assemble(e,[text('#WOW2023 | 40 | Let’s Analyze New Product Sales',80,14,840,55,20,'#064F59',bold=True),text('No sales in the same month a year earlier. 2020 is the first available year.',32,72,902,38,13),control('Sales month',931,27,241),view(n,20,109,1160,610),text('●  Furniture',75,730,260,46,14,'#056571',bold=True),text('●  Office Supplies',448,730,282,46,14,'#668F87',bold=True),text('●  Technology',830,730,270,46,14,'#E05542',bold=True)])


if __name__ == '__main__':
    build()
