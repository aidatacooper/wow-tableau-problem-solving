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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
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


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH=1100,900,'discovery'
INPUT=0
REQUIRED_PARAMS=["SLICE BY...","SEPARATE SEGMENTS?","SEPARATE YEARS?","REFERENCE LINE?"]

def prepare(hp,db,target):
    from collections import Counter
    import csv
    # The challenge CSV rounds currency to dollars. Match each published
    # record to the full precision sample orders by the common dimensions.
    fields=['Product Name','Customer Name','City','Sub-Category','Segment','Quantity','Ship Mode','Category','State','Region']
    select=', '.join('"'+s+'"' for s in fields)
    a=sql(db,'select '+select+',"Order Date","Sales","Profit" from @')
    rows=list(csv.DictReader((ROOT/'inputs/Sample - Superstore 2018.csv').open(encoding='utf-8-sig',newline='')))
    def source_key(x):return tuple(x[f] for f in fields)+(x['Order Date'].split('/')[-1],)
    def order_key(y):return tuple(map(str,y[:-3]))+(str(y[-3].year+1),)
    assert Counter(map(source_key,rows))==Counter(map(order_key,a))
    m={source_key(x):x['Manufacturer'] for x in rows}
    assert all(m[source_key(x)]==x['Manufacturer'] for x in rows)
    data=[(m[order_key(y)],y[0],y[1],y[2],y[3],y[4],y[7],y[8],y[9],order_key(y)[-1],y[-2],y[-1]) for y in a]
    write_model(hp,target,'Maker:t|Product:t|Customer:t|City:t|Subcategory:t|Segment:t|Family:t|State:t|Region:t|Year key:t|Sales:n|Profit:n',data)

def render(e,info):
    split,segments,years,ref=REQUIRED_PARAMS
    fields={'SUB-CATEGORY':'Subcategory','MANUFACTURER':'Maker','PRODUCT NAME':'Product','CUSTOMER':'Customer'}
    choose(e,split,list(fields),'CUSTOMER')
    for k in [segments,years]:choose(e,k,['YES','NO'],'YES')
    choose(e,ref,['NONE','AVERAGE'],'AVERAGE')
    dimension(e,'Item',"CASE [Parameters].["+split+"] "+' '.join("WHEN '"+k+"' THEN ["+v+"]" for k,v in fields.items())+" END")
    dimension(e,'Year panel',"IF [Parameters].["+years+"]='YES' THEN [Year key] ELSE 'ALL YEARS' END")
    dimension(e,'Segment panel',"IF [Parameters].["+segments+"]='YES' THEN UPPER([Segment]) ELSE 'ALL SEGMENTS' END")
    dimension(e,'Point',"[Item]+'|'+[Segment]+'|'+[Year panel]")
    dimension(e,'Sliced by',"'SLICED BY: '+[Parameters].["+split+"]+' & SEGMENT'")
    dimension(e,'Period and client',"[Year panel]+', '+UPPER([Segment])")
    dimension(e,'Identifier',"[Parameters].["+split+"]")
    for k in ('Sales','Profit'):
        e.set_field_format(k,'c$#,##0;-$#,##0;$0')
        e.add_calculated_field(k+' by point','ROUND({ FIXED [Item],[Segment],[Year panel] : SUM(['+k+']) },0)',default_format='c$#,##0;($#,##0);$0')
        e.add_calculated_field(k+' AVERAGE',"IF [Parameters].["+ref+"]='AVERAGE' THEN ["+k+"] END",default_format='c$#,##0;($#,##0);$0')
    for field in ('Sales','Profit'):
        amount="ROUND(SUM(["+field+"]),0)"
        absolute="STR(INT(ABS("+amount+")))"
        display="IF "+amount+"<0 THEN '-$' ELSE '$' END + IF LEN("+absolute+")>3 THEN LEFT("+absolute+",LEN("+absolute+")-3)+','+RIGHT("+absolute+",3) ELSE "+absolute+" END"
        e.add_calculated_field(field+' label',display,datatype='string',role='measure')
    n='Discovery';e.add_worksheet(n)
    tip=['ATTR(Period and client)','ATTR(Identifier)','Sales label','Profit label']+['SUM(Sales AVERAGE)','SUM(Profit AVERAGE)']
    colors={'Consumer':'#58C7C8','Corporate':'#FBD044','Home Office':'#A9A6DA'}
    e.configure_chart(n,mark_type='Circle',columns=['Year panel','SUM(Sales)'],rows=['Segment panel','SUM(Profit)'],detail='Item',color='Segment',color_map=colors,tooltip=tip)
    e.configure_custom_tooltip(n,[dict(field='ATTR(Period and client)',bold=True),dict(text='\n'),dict(field='ATTR(Identifier)',fontcolor='#858585'),dict(text=':\t',fontcolor='#858585'),dict(field='Item'),dict(text='\nProfit:\t',fontcolor='#858585'),dict(field='Profit label',bold=True),dict(text='\nSales:\t',fontcolor='#858585'),dict(field='Sales label',bold=True)])
    for k in ('Sales','Profit'):
        r=e.add_reference_line(n,axis_field='SUM('+k+')',value_field='SUM('+k+' AVERAGE)',formula='average',scope='per-pane',label_type='value')
        e.configure_reference_line_style(n,r.split("'")[1],{'line-pattern-only':'dotted','stroke-color':'#A9A9A9','line-visibility':'on','stroke-size':'2','color':'#888888','font-size':'9','text-align':'right' if k=='Sales' else 'left','vertical-align':'bottom' if k=='Sales' else 'top','fill-above':'#00000000','fill-below':'#00000000'})
    clean(e,n,hide_gridlines=True,hide_zeroline=True,hide_table_dividers=False,table_dividers=[dict(scope=k,line_pattern='solid',stroke_color='#EEEEEE') for k in ('cols','rows')],pane_mark_style={'size':'1.45','mark-transparency':'174','has-stroke':'true','stroke-color':'#FFFFFF'},
        axis_style=dict(per_field=[dict(field='SUM('+k+')',scope=scope,attr='title',value=k.upper()) for k,scope in [('Sales','cols'),('Profit','rows')]]+[dict(attr='color',value='#888888'),dict(attr='font-size',value='9')]),
        label_formats=[dict(field=nm,attr=att,value=val) for nm in ('Segment panel','Year panel') for att,val in [('text-align','center'),('vertical-align','center'),('font-size','11')]]+[dict(field='Segment panel',attr='text-orientation',value='-90')],header_formats=[dict(field='Segment panel',attr='width',value='41')])
    def sheet(name):return dict(type='worksheet',name=name,fit='entire',show_title=False)
    cards=[]
    for k,f in [('Marks','COUNTD(Point)'),('Sales','SUM(Sales)'),('Profit','SUM(Profit)')]:
        e.add_worksheet(k)
        extras=['ATTR(Sliced by)'] if k=='Marks' else ['MIN('+k+' by point)','MAX('+k+' by point)']
        e.configure_chart(k,mark_type='Text',label=f,label_extra=extras)
        line=[dict(field=extras[0],fontsize=10)] if k=='Marks' else [dict(text='MIN: ',fontsize=10),dict(field=extras[0],fontsize=10),dict(text=' MAX: ',fontsize=10),dict(field=extras[1],fontsize=10)]
        e.configure_custom_label(k,[dict(field=f,fontsize=24,fontcolor='#34343A'),dict(text='\nTOTAL '+k.upper()+'\n',fontsize=14,fontcolor='#34343A'),*[dict(**a,fontcolor='#283745') for a in line]])
        clean(e,k,hide_axes=True,hide_gridlines=True,disable_tooltip=True,pane_cell_style={'text-align':'center','vertical-align':'center'})
        cards.append(sheet(k))
    def txt(a,w=None,c='#293945',size=10):
        return dict(type='text',text=a,font_size=size,font_color=c,**({'fixed_size':w} if w else {}))
    def row(a,h):return dict(type='container',direction='horizontal',fixed_size=h,children=a)
    legend=[txt('SEGMENT',70)]
    for seg,c in colors.items():
        legend.extend([txt('■',26,{'Consumer':'#8CD9D9','Corporate':'#FCDE75','Home Office':'#BCBBE0'}[seg],15),txt(seg.upper(),94)])
    legend.extend([txt(' '),txt('#WORKOUTWEDNESDAY WEEK 38 | @ANNUJACKSON',340)])
    e.set_worksheet_rich_title(n,[dict(text='SALES vs. PROFIT',fontsize=15,fontcolor='#293945')])
    zones=[row(cards,111),dict(sheet(n),show_title=True,style={'margin':'4'}),row([dict(type='paramctrl',parameter=k,mode='compact',style={'margin':'4'}) for k in REQUIRED_PARAMS],53),row(legend,41)]
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',style={'margin':'8'},children=zones))
    e.set_active_dashboard(DASH)
    e.add_dashboard_action(DASH,'filter',source_sheet=n,target_sheets=['Sales','Profit','Marks'],fields=['Item','Segment','Year panel'],event_type='on-select',clear_behavior='show-all',caption='Recalculate selection')


if __name__ == '__main__':
    build()
