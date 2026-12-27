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


W,H,DASH=1250,750,'Executive sales'
INPUT=0
REQUIRED_PARAMS=[]

FILTERS=['Category','Sub-Category','Region','Segment']


def prepare(hp,db,target):
    data=sql(db,'''SELECT "Category","Sub-Category","Region","Segment",
                       EXTRACT(year FROM "Order Date")::int,EXTRACT(month FROM "Order Date")::int,
                       SUM("Sales"),SUM("Profit"),SUM("Quantity"),SUM("Discount")
                       FROM @ GROUP BY 1,2,3,4,5,6 ORDER BY 1,2,3,4,5,6''')
    last=max(r[4] for r in data)
    rows=[]
    for cat,sub,region,segment,y,m,sales,profit,qty,discount in data:
        rows.append((cat,sub,region,segment,str(y),m,date(y,m,1).strftime('%B %Y'),
                     round(sales*10000),round(profit*10000),qty,round(discount*100),'Current' if y==last else 'Prior'))
    write_model(hp,target,'Category:t|Sub-Category:t|Region:t|Segment:t|Year:t|Month:i|Period:t|'
                'Sales units:i|Profit units:i|Quantity:i|Discount units:i|Window:t',rows)
    return last


def render(e,last):
    for field in ('Sales','Profit','Discount'):
        scale=100 if field=='Discount' else 10000
        e.add_calculated_field(field,'['+field+' units] / '+str(scale)+'.0',
                               default_format='n#,##0' if field=='Discount' else 'c$#,##0')
    e.set_field_format('Quantity','n#,##0')
    # Normalize different years to a shared calendar while preserving one point per distinct month.
    e.add_calculated_field('Calendar month','MAKEDATE(2000,INT([Month]),1)',
                           datatype='date',role='dimension',default_format='dmmm')
    kpi='Latest year'
    e.add_worksheet(kpi)
    e.configure_chart(kpi,mark_type='Text',columns=['Measure Names'],
        measure_values=['SUM(Sales)','SUM(Profit)','SUM(Quantity)','SUM(Discount)'],
        filters=[dict(column='Window',values=['Current'])])
    clean(e,kpi,hide_gridlines=True,hide_borders=True,
        pane_cell_style={'font-size':'20','text-align':'center','vertical-align':'center'})
    e.set_worksheet_title(kpi,f'{last}   /   KPIs')
    for field in ['Sales','Profit']:
        e.add_worksheet(field)
        key='SUM('+field+')'
        shade=field+' backdrop'
        e.add_calculated_field(shade,'['+field+']',default_format='c$#,##0')
        back='SUM('+shade+')'
        e.configure_layered_chart(field,columns=['Year','EXACTDATE(Calendar month)'],rows=[back,key],panes=[
            dict(axis=back,mark_type='Area',tooltip=['ATTR(Period)'],mark_style={'mark-color':'#EDEDED'}),
            dict(axis=key,mark_type='Line',tooltip=['ATTR(Period)'],mark_style={'mark-color':'#4E79A7','size':'1.1'})])
        for pane,metric in enumerate([back,key]):
            e.configure_custom_tooltip(field,[dict(field='ATTR(Period)',bold=True),
                    dict(text='\n'+field+'   '),dict(field=metric,bold=True)],pane_index=pane)
        clean(e,field,hide_gridlines=True,hide_zeroline=True,axis_style={'per_field':[
              dict(field='EXACTDATE(Calendar month)',attr='title',scope='cols',value=''),
              dict(field=back,attr='title',scope='rows',value='')]})
        e.set_worksheet_title(field,field.upper())
    for f in FILTERS:
        e.add_shared_filter(f,all_members=True)
    edge={'border-color':'#D4D4D4','border-style':'solid','border-width':'1'}
    def panel(name,top,bottom,weight):
        return dict(type='worksheet',name=name,fit='entire',show_title=True,weight=weight,style={
            **edge,'background-color':'#FFFFFF','margin-left':'20','margin-right':'20',
            'margin-top':str(top),'margin-bottom':str(bottom),'padding-left':'10','padding-right':'10',
            'padding-top':'5','padding-bottom':'5'})
    # Five explicit flow containers, with no absolute coordinates or floating cards.
    header=dict(type='container',direction='horizontal',fixed_size=50,children=[
        dict(type='text',text='FILTERS',font_size=13,style={'padding-left':'4'}),
        dict(type='text',text='≡',font_size=18,fixed_size=30,font_color='#536675')])
    sidebar=dict(type='container',direction='vertical',fixed_size=177,
        style={'padding-left':'10','padding-right':'10'},children=[
            header,dict(type='empty',fixed_size=1,style={'background-color':'#D4D4D4'}),
            *[dict(type='filter',field=f,worksheet='Sales',mode='checkdropdown',show_all=True,
                   values='relevant',fixed_size=62,style={'margin':'5'}) for f in FILTERS],
            dict(type='empty',weight=1)])
    cards=dict(type='container',direction='vertical',style={'background-color':'#F5F5F5'},
               children=[panel(kpi,20,10,15),panel('Sales',10,10,25),panel('Profit',10,20,25)])
    body=dict(type='container',direction='horizontal',style=edge,children=[sidebar,cards])
    layout=dict(type='container',direction='vertical',style={'margin':'8'},children=[
        dict(type='text',text='EXECUTIVE SALES',fixed_size=65,font_size=26,font_color='#373737',
             style={'padding-left':'8'}),
        dict(type='empty',fixed_size=2,style={'background-color':'#555555'}),body])
    e.add_dashboard(DASH,W,H,layout=layout)
    e.set_active_dashboard(DASH)


if __name__ == '__main__':
    build()
