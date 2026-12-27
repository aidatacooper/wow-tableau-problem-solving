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



W, H, DASH = 1200, 900, 'National profit ratio'
PALETTE = ['#67001f','#bb2a33','#e58267','#facdb5','#c2ddec','#6bacd1','#2a72b2','#053061']


def bucket(v):
    return str(max(0,min(7,int((v+1)*4))))


def model(hp, db, target):
    totals = defaultdict(lambda: defaultdict(lambda:[0.,0.]))
    for code,state,row,col,yr,sales,profit in query(db, '''"Abbreviation","State","RowRow","Space",
        EXTRACT(YEAR FROM "Order Date"),"Sales","Profit"'''):
        cell = totals[code,state,int(row),int(col)]
        if yr and sales is not None:
            cell[int(yr)][0] += sales
            cell[int(yr)][1] += profit or 0
    records = []
    for (code,state,row,col), data in totals.items():
        def ratio(y):
            sales, profit = data[y]
            return profit/sales
        a,b=ratio(2017),ratio(2018)
        records.append((code,state,f'{row:02d}',f'{col:02d}',a,b,bucket(a),bucket(b),b-a,1.,1.))
    packed(hp,target,'Code|State|Row|Column|Prior:n|Current:n|Outer|Inner|Change:n|A:n|B:n',records)


def render(e):
    palette={str(i):c for i,c in enumerate(PALETTE)}
    for field in ('Prior','Current','Change'):e.set_field_format(field,'p0%')
    e.add_calculated_field('YoY','ROUND(100*([Current]-[Prior]),0)')
    e.add_calculated_field('Tile label',"IF [YoY]=0 THEN '━' ELSE (IF [YoY]>0 THEN '▲' ELSE '▼' END)+' '+STR(INT(ABS([YoY])))+'%' END",datatype='string',role='dimension')
    n='Profit map';e.add_worksheet(n)
    border={'has-stroke':'true','stroke-color':'#ffffff'}
    e.configure_layered_chart(n,rows=['Row','AVG(A)','AVG(B)'],columns=['Column'],
        panes=[dict(axis='AVG(A)',mark_type='Square',color='Outer',color_map=palette,
                    detail='State',tooltip=['AVG(Prior)'],mark_style={**border,'size':'2.97','mark-labels-show':'false'}),
               dict(axis='AVG(B)',mark_type='Square',color='Inner',color_map=palette,
                    detail='State',label='Tile label',tooltip=['Code','AVG(Current)','AVG(Change)'],
                    mark_style={**border,'size':'1.90','mark-labels-cull':'false','mark-labels-show':'true'})])
    e.configure_custom_label(n,[dict(field='Code',fontsize=14,fontname="Tableau Bold",bold=True),dict(text='\n'),dict(field='Tile label',fontsize=11,fontname='Tableau Bold',bold=True)],pane_index=1)
    for j,(k,year) in enumerate([('Prior',2017),('Current',2018)]):
        e.configure_custom_tooltip(n,[dict(field='State',bold=True),dict(text=' had a profit ratio of '),dict(field=f'AVG({k})',bold=True),dict(text=' in '+str(year))],pane_index=j,show_buttons=False)
    label={'text-align':'center','vertical-align':'center','font-size':'11','font-weight':'bold','color-mode':'auto'}
    style(e,n,panes_style=[{},dict(datalabel_style=label)],hide_band_color=True,hide_borders=True,
          label_formats=[dict(field=k,display='false') for k in ['Row','Column']],hide_table_dividers=True,
          axis_style=dict(per_field=[dict(field=k,scope='rows',attr='display',value='false') for k in ['AVG(A)','AVG(B)']],
          encodings=[dict(field=k,scope='rows',min=0,max=2,**{'range-type':'fixed','class':'0'}) for k in ['AVG(A)']]))
    def title(txt,x,y,w,h,sz,bold=False,col='#161f2c',align='0'):
        return zone('text',x,y,w,h,runs=[dict(text=txt,font_size=sz,font_alignment=align,font_color=col,font_name='Tableau Bold' if bold else 'Tableau Book',bold=bold)])
    def rect(x,y,w,h,color='#333333'):
        return zone('empty',x,y,w,h,style={'background-color':color})
    zones=[sheet(n,51,86,1098,766),rect(0,0,1200,76,'#f5f5f5'),
           title('HOW HAS OUR PROFIT RATIO CHANGED NATIONALLY?',21,12,945,34,18,True),
           title('COMPARING 2018 VS. 2017',21,46,640,22,10),
           title('ANNUAL PROFIT RATIO',1034,0,166,28,9,False,'#333333','1'),
           title('-100%',1042,44,67,23,9),title('100%',1152,44,47,23,9)]
    for j,color in enumerate(PALETTE):zones.append(rect(1046+j*18,30,18,14,color))
    zones+=[rect(1118,42,1,24),rect(943,804,47,1),*[rect(958+4*k,813+k,4,1) for k in range(8)],
            title('2018',999,795,68,23,9,True),title('2017',999,811,68,23,9,True),
            title('#WORKOUTWEDNESDAY2019 WEEK 10',5,866,470,30,9,False,'#465772'),
            title('WORKOUT BY: @ANNUJACKSON',1001,866,199,30,9,False,'#465772')]
    dashboard(e,zones)

if __name__ == "__main__":
    build()
