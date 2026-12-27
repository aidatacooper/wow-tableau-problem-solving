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
def chart(e,n,kind,x=None,y=None,**kw):
    e.add_worksheet(n)
    e.configure_chart(n,mark_type=kind,columns=x or [],rows=y or [],**kw)
    clean(e,n,hide_gridlines=True)
    return n

def state_map(e,n,color,**kw):
    e.set_field_geographic_role('State','state')
    e.set_geocoding_context(country='United States')
    return chart(e,n,'Map',geographic_field='State',color=color,**kw)


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH = 800,600,'Sales portal'
INPUT=0
ACTION_ONLY=['Display']
REQUIRED_PARAMS=["Display"]

def prepare(hp,db,target):
    """Define the three menu symbols as native Tableau line segments."""
    import math
    marks=[]
    for key in ('Category','States','Monthly'):
        paths=[]
        def line(*nodes):paths.append(nodes)
        def arc(x,y,r,lo=0,hi=360):
            line(*[(x+math.cos(math.radians(a))*r,y+math.sin(math.radians(a))*r) for a in range(lo,hi+1,4)])
        if key=='Category':
            line((11,3),(43,3),(53,13),(53,61),(11,61),(11,3))
            line((43,3),(43,13),(53,13))
            for y in (22,34,46):
                line((19,y-3),(25,y-3),(25,y+3),(19,y+3),(19,y-3))
                line((31,y),(46,y))
        elif key=='States':
            arc(30,26,20)
            arc(30,26,25,-42,135)
            line((48,9),(54,3))
            line((30,51),(30,60))
            line((23,60),(37,60))
            line((15,13),(20,15),(21,20),(29,23),(24,28),(18,29),(17,33),(16,35))
            line((23,8),(28,16),(33,16),(35,22),(30,26),(34,31),(32,39),(38,37),(42,30),(49,28))
            line((33,7),(40,12),(36,16),(33,15))
        else:
            arc(32,32,28)
            line((32,11),(32,32),(44,32))
        for k,(xoff,yoff) in enumerate(((0,0),(-1,-.3),(1,.3),(0,-1),(0,1))):
            for j,path in enumerate(paths):
                for row,(x,y) in enumerate(path):
                    marks.append((key,str(k)+'/'+str(j),str(row).zfill(3),x+xoff,64-y-yoff,'Base' if k==0 else 'Bold'))
    t=sql(db,'select "State","Category","Sub-Category","Order Date","Sales","Profit" from @')
    assert len(t)>len(marks)
    rows=[(s,c,k,date(d.year,d.month,1),float(v),float(p),*(marks[j] if j<len(marks) else (None,)*6)) for j,(s,c,k,d,v,p) in enumerate(t)]
    write_model(hp,target,'State:t|Category:t|Sub-Category:t|Month:d|Sales:n|Profit:n|Icon:t|Stroke:t|Path:t|X:n|Y:n|Weight:t',rows)
def render(e,info):
    free(e,'Display','Hide')
    money(e,'Sales','Profit')
    which=keep(e,'Active shape',"[Weight]='Base' OR [Parameters].[Display]=[Icon]")
    for metric in ['Sales','Profit']:
        expr='SUM(['+metric+'])'
        absolute='INT(ROUND(ABS('+expr+')))'
        e.add_calculated_field(metric+' dollars',f"""(IF {expr}<0 THEN '-$' ELSE '$' END) +
            IF {absolute}>=1000 THEN STR(INT({absolute}/1000))+','+RIGHT('000'+STR({absolute}%1000),3) ELSE STR({absolute}) END""",datatype='string',role='measure')
    zones=[text(' ',0,0,W,H,1),text('My Sales Portal',245,0,310,50,18,'#333333',bold=True)]
    for j,(key,title) in enumerate(zip(['Category','States','Monthly'],['Sales by Category','Sales by State','Sales over Time'])):
        menu='Icon '+key
        dimension(e,'Select '+key,"IF [Parameters].[Display]='"+key+"' THEN 'Hide' ELSE '"+key+"' END")
        e.add_worksheet(menu)
        e.configure_layered_chart(menu,columns=['MIN(X)'],rows=['MIN(Y)'],panes=[dict(axis='MIN(Y)',mark_type='Line',detail='Stroke',path='Path',color='Select '+key,color_map={key:'#111111','Hide':'#000000'},mark_style={'size':'0.58'})],filters=which+[dict(column='Icon',values=[key])])
        clean(e,menu,hide_borders=True,axis_style={'encodings':[{'field':col,'scope':scope,'class':'0','field-type':'quantitative','attr':'space','type':'space','min':-2.0,'max':66.0,'range-type':'fixed'} for col,scope in [('MIN(X)','cols'),('MIN(Y)','rows')]]},hide_axes=True,hide_gridlines=True,hide_zeroline=True)
        e.configure_custom_tooltip(menu,[dict(text=['Click to show sales by category','Click to see sales by state on a map','Click to see sales over time'][j])])
        zones.extend([view(menu,101+j*263,72,70,66),text(title,21+j*263,129,232,38,15)])
        e.add_calculated_field('Visible '+key,"[Parameters].[Display]='"+key+"'",datatype='boolean',role='dimension')
        f=keep(e,'Open '+key,"[Parameters].[Display]='"+key+"'")
        e.add_worksheet(key)
        if key=='States':
            e.set_field_geographic_role('State','state')
            e.set_geocoding_context(country='United States')
            e.configure_chart(key,mark_type='Map',geographic_field='State',color='SUM(Sales)',filters=f,tooltip=['Sales dollars'])
            e.configure_worksheet_style(key,map_style={'washout':1},pane_mark_style={'mark-transparency':'206','has-stroke':'true','stroke-color':'#8B8B8B'},hide_table_dividers=True)
            t=[('State','State'),('Sales','SUM(Sales)')]
        elif key=='Monthly':
            e.set_field_format('Month','iyyyy')
            dimension(e,'Month of Order Date',"DATENAME('month',[Month])+' '+STR(YEAR([Month]))")
            e.configure_chart(key,mark_type='Line',columns=['EXACTDATE(Month)'],rows=['SUM(Sales)'],filters=f,tooltip=['ATTR(Month of Order Date)','Sales dollars'])
            e.configure_worksheet_style(key,hide_table_dividers=True,pane_mark_style={'size':'1.04','mark-color':'#4E79A7'},
                axis_style={'encodings':[{'class':'0','field':'EXACTDATE(Month)','scope':'cols','type':'space','field-type':'quantitative','attr':'space','major-spacing':'1','major-units':'years','major-origin':'#2013-01-01#'}],'per_field':[dict(field='EXACTDATE(Month)',scope='cols',attr='title',value='Month of Order Date')]})
            t=[('Month of Order Date','ATTR(Month of Order Date)'),('Sales','SUM(Sales)')]
        else:
            e.configure_chart(key,mark_type='Bar',columns=['SUM(Sales)'],rows=['Category','Sub-Category'],color='SUM(Profit)',sort_field='Sub-Category',sort_descending='SUM(Sales)',filters=f,tooltip=['Profit dollars','Sales dollars'])
            e.configure_worksheet_style(key,hide_sort_controls=True,header_formats=[dict(field=v,attr='width',value='82') for v in ('Category','Sub-Category')],
                label_formats=[dict(field=v,attr='text-align',value='left') for v in ('Category','Sub-Category')])
            t=[('Category','Category'),('Sub-Category','Sub-Category'),('Profit','SUM(Profit)'),('Sales','SUM(Sales)')]
        tips=[]
        for name,field in t:
            tips.extend([dict(text=('\n' if tips else '')+name+':\t',fontcolor='#777777'),dict(field=(name+' dollars' if name in ['Sales','Profit'] else field),bold=True)])
        e.configure_custom_tooltip(key,tips)
        zones.append(view(key,8,168,784,426,visibility=dict(field='Visible '+key,initially_visible=False)))
    assemble(e,zones)
    for key in ['Category','States','Monthly']:
        e.add_dashboard_action(DASH,'parameter',source_sheet='Icon '+key,source_field='Select '+key,target_parameter='Display',event_type='on-select',clear_behavior='set-value',clear_value='s:LROOT:Hide',caption='Open '+key)


if __name__ == '__main__':
    build()
