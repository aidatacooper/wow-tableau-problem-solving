"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'
TEAL = '#009999'
INK = '#253444'


def query(db, fields, tail=''):
    return db.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def packed(hp, target, fields, rows):
    extract(hp, target, [(f.split(':')[0], f.split(':')[1] if ':' in f else 's')
                         for f in fields.split('|')], rows)


def param(e, name, default, values):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=values)


def control(name, x, y, w=178):
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='compact')


def dim(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


def kept(e, test):
    dim(e, 'Visible', 'IF ' + test + ' THEN "Yes" ELSE "No" END')
    return [dict(column='Visible', values=['Yes'])]


def chart(e, name, kind, **kw):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type=kind, **kw)


def style(e, name, **kw):
    opts = dict(hide_gridlines=True, hide_col_field_labels=True, hide_row_field_labels=True,
                hide_zeroline=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **{**opts, **kw})


def hide(*fields):
    return {'per_field': [dict(field=f, scope=scope, attr='display', value='false')
                          for scope, f in fields]}


def action(e, sheet_name, field, parameter, event='on-select', aggregation='attr'):
    e.add_dashboard_action(DASH, 'parameter', source_sheet=sheet_name,
                           source_field=field, target_parameter=parameter,
                           aggregation=aggregation, event_type=event)


def heading(title, width=None, size=18):
    return text(title, 14, 10, width or W-28, 48, size, TEAL)



W, H, DASH = 700, 700, 'Pareto by product'


def model(hp, db, target):
    categories = defaultdict(list)
    for sub,order,sales in query(db,'"Sub-Category","Order ID",SUM("Sales")',
                                 'GROUP BY 1,2 ORDER BY 1,3 DESC,2'):
        categories[sub].append((order,sales))
    all_sales = dict(query(db,'"Order ID",SUM("Sales")','GROUP BY 1'))
    records = []
    for index,(sub,orders) in enumerate(categories.items()):
        orders.sort(key=lambda pair:(-all_sales[pair[0]],pair[0]))
        total = sum(v for k,v in orders)
        running = 0
        for i,(order,v) in enumerate(orders,1):
            running += v
            records.append((sub,str(index//4+1),str(index%4+1),order,i,v,
                            f'{i:04d}',i/len(orders),running/total,1.18))
    packed(hp,target,'Product|Row|Column|Order ID|Rank:i|Revenue:n|Step|Orders:n|Sales:n|Label height:n',records)


def render(e):
    param(e,'Compare','Sales',['Sales','Orders'])
    e.add_parameter('Threshold',datatype='real',domain_type='any',default_value='0.7972212774079328',default_format='p0%')
    e.add_calculated_field('Hover point','IF [Parameters].[Compare]="Sales" THEN [Sales] ELSE [Orders] END')
    for field in ('Sales','Orders'):
        e.add_calculated_field(field+' target',f'IF [Parameters].[Compare]="{field}" THEN [Parameters].[Threshold] ELSEIF [Hover point]>=[Parameters].[Threshold] THEN [{field}] END')
    dim(e,'Section','IF [Hover point]<[Parameters].[Threshold] THEN "Before" ELSE "After" END')
    e.add_parameter('Focus',datatype='string',domain_type='any',default_value='Accessories')
    for f in ['Sales','Orders']:
        e.add_calculated_field(f+' cross','{ FIXED : MIN(IF [Product]=[Parameters].[Focus] AND [Hover point]>=[Parameters].[Threshold] THEN ['+f+'] END) }')
    dim(e,'Title',"STR(INT(ROUND([Sales cross]*100)))+'% of Sales by '+STR(INT(ROUND([Orders cross]*100)))+'% of Orders  /  '+[Parameters].[Focus]")
    for field in ['Sales','Orders','Hover point','Sales target','Orders target']:
        e.set_field_format(field,'p0%')
    chart(e,'Title','Text',label='Title',label_runs=[dict(field='Title',fontsize='13',bold=True),
        dict(text='\nHow does each subcategory compare?\nHover to compare',fontsize='10')])
    style(e,'Title',pane_cell_style={'font-size':'19','text-align':'left'},disable_tooltip=True)
    name = 'Concentration'
    e.add_worksheet(name)
    e.configure_layered_chart(name,columns=['Column','AVG(Orders)'],rows=['Row','MIN(Sales)','MIN(Label height)'],hide_axes=True,
        panes=[dict(axis='MIN(Sales)',mark_type='Line',path='Step',detail='Product',
                    color='Section',color_map={'Before':'#76b7b2','After':'#bab0ac'},
                    tooltip=['Product','MIN(Rank)','MIN(Sales)','AVG(Orders)','MIN(Hover point)'],
                    mark_style={'size':'0.96','line-interpolation':'linear'}),
               dict(axis='MIN(Label height)',mark_type='Text',label='Product',mark_style={'mark-color':'#293641'})])
    e.configure_custom_tooltip(name,[dict(field='Product',bold=True),dict(text='\n\nSales '),dict(field='MIN(Sales)'),dict(text='\nOrders '),dict(field='AVG(Orders)')],pane_index=0)
    for f in ('Sales','Orders'):
        line = e.add_reference_line(name,axis_field=('MIN(Sales)' if f=='Sales' else 'AVG(Orders)'),value_field=f'MIN({f} target)',
                                    formula='min',scope='per-pane',label_type='value')
        e.configure_reference_line_style(name,line.split("'")[1],
                    {'line-pattern-only':'dotted','stroke-color':'#b3b3b3'})
    style(e,name,hide_axes=True,label_formats=[dict(field=f,attr='display',value='false') for f in ['Column','Row']],axis_style={'encodings':[
        dict(field=f,scope='rows',range_type='fixed',min=0,max=1.33,**{'class':'0'},**flags)
        for f,flags in [('MIN(Sales)',{}),('MIN(Label height)',dict(synchronized='true',fold='true'))]]})
    dashboard(e,[sheet('Title',10,6,510,78),control('Compare',523,5,155),
        sheet(name,7,93,684,598)])
    action(e,name,'Product','Focus',event='on-hover')
    action(e,name,'MIN(Hover point)','Threshold',event='on-hover',aggregation='min')

if __name__ == "__main__":
    build()
