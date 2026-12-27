"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from datetime import timedelta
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
        model_path=paths[INPUT]
        editor = TWBEditor('')
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH=900,500,'cohort retention'
INPUT=0
REQUIRED_PARAMS=["Cohort"]

def prepare(hp,db,target):

    days={d.to_date() for d, in sql(db,'select distinct "Order Date" from @')}
    weeks={d-timedelta(days=(d.weekday()+1)%7) for d in days}
    return sorted(str(w) for w in weeks if w+timedelta(days=90)<=max(days) and all(w+timedelta(weeks=j) in weeks for j in range(13)))

def render(e,info):
    choose(e,'Cohort',info,'2018-09-02')
    calc=e.add_calculated_field
    calc('Week index',"FLOOR(DATEDIFF('day',DATE([Parameters].[Cohort]),[Order Date])/7)",datatype='integer',role='dimension')
    calc('Member',"{ FIXED [Customer Name] : MAX(IF [Week index]=0 THEN 1 ELSE 0 END) }")
    calc('Initial',"{ FIXED : COUNTD(IF [Week index]=0 THEN [Customer Name] END) }")
    calc('Returns','COUNTD(IF [Member]=1 THEN [Customer Name] END)')
    calc('Retention','[Returns]/MIN([Initial])')
    calc('Curve','[Retention]')
    for k in ['Curve','Retention']:e.set_field_format(k,'p0.0%')
    f=keep(e,'Window','[Week index]>=0 AND [Week index]<=12')
    calc('Last week','{ FIXED : COUNTD(IF [Week index]=12 AND [Member]=1 THEN [Customer Name] END) }')
    calc('Final share','[Last week]/[Initial]',default_format='p0.0%')
    dimension(e,'Unit',"IF [Week index]=1 THEN ' week' ELSE ' weeks' END")
    for label,expr in [('First Sunday','DATE([Parameters].[Cohort])'),('Sunday',"DATEADD('day',INT([Week index])*7,DATE([Parameters].[Cohort]))")]:
        dimension(e,label,"STR(MONTH("+expr+"))+'/'+STR(DAY("+expr+"))+'/'+STR(YEAR("+expr+"))")
    tips=['Returns','MIN(Initial)','MIN(Last week)','MIN(Final share)','ATTR(Unit)','ATTR(First Sunday)','ATTR(Sunday)']
    calc('Week position','FLOAT([Week index])',default_format='n0')
    n='Returning customers';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['MIN(Week position)'],rows=['Curve','Retention'],filters=f,panes=[dict(axis='Curve',mark_type='Line',path='Week index',tooltip=tips,mark_style={'mark-color':'#CACACA'}),dict(axis='Retention',mark_type='Circle',detail='Week index',label='Retention',tooltip=tips,mark_style={'mark-color':'#499894','size':'1.35','mark-labels-show':'true','mark-labels-cull':'false'})])
    for idx,y in enumerate(['Curve','Retention']):
        e.configure_custom_tooltip(n,[dict(text='The Number\n',bold=True),dict(field='MIN(Week position)'),dict(text='-week retention rate | '),dict(field=y,bold=True),dict(text=' ( '),dict(field='Returns'),dict(text=' / '),dict(field='MIN(Initial)'),dict(text=' )\n\n'),dict(text='The Story\n',bold=True),dict(field='MIN(Initial)'),dict(text=' distinct customers placed an order during the week beginning '),dict(field='ATTR(First Sunday)'),dict(text='. '),dict(field='MIN(Week position)'),dict(field='ATTR(Unit)'),dict(text=' later, the week beginning '),dict(field='ATTR(Sunday)'),dict(text=', '),dict(field='Returns'),dict(text=' of those '),dict(field='MIN(Initial)'),dict(text=' customers placed another order.')],pane_index=idx)
    e.configure_custom_label(n,[dict(field='Retention',fontcolor='#499894',fontsize=9,bold=True)],pane_index=1)
    e.set_worksheet_rich_title(n,[dict(text='<MIN(Final share)> ',bold=True,fontsize=14,fontcolor='#499894'),dict(text='(<MIN(Last week)> / <MIN(Initial)>) ',fontsize=11,fontcolor='#499894'),dict(text='of customers who placed orders in the week beginning <ATTR(First Sunday)>, placed an order 12 weeks later',fontsize=11)])
    clean(e,n,pane_datalabel_style={'color':'#499894','font-weight':'bold','vertical-align':'top'},axis_style={'encodings':[{'field':'MIN(Week position)','scope':'cols','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':'-0.6','max':'12.6','major-spacing':'1','major-origin':'0'},{'field':'Curve','class':'0','scope':'rows','type':'space','attr':'space','field-type':'quantitative','major-origin':'0','major-spacing':'0.25','range-type':'fixed','min':-0.04,'max':1.12}],'per_field':[dict(field='MIN(Week position)',scope='cols',attr='title',value='Weeks Since Initial Week'),dict(field='Curve',scope='rows',attr='title',value='Percent of Customers Retained')]},header_formats=[dict(field='Retention',attr='display',value='false')])
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',style={'padding-'+side:'30' for side in ('top','bottom','left','right')},children=[dict(type='container',direction='horizontal',fixed_size=64,children=[dict(type='text',text='What is our 12-week customer retention for a given 12-week period?',fixed_size=680,font_size=14),dict(type='paramctrl',parameter='Cohort',mode='compact')]),dict(type='worksheet',name=n,fit='entire',show_title=True)]))
    e.set_active_dashboard(DASH)

if __name__=='__main__':build()
