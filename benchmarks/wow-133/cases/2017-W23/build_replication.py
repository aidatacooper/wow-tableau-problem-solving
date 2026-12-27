"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter, defaultdict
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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]


def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)


W,H,DASH=800,735,'national parks'
INPUT=0
REQUIRED_PARAMS=["Highlight a Park"]

PARKS=['National Park','National Historical Park']
FOCUS={'Grand Canyon':'#0c4e6f','Great Smoky Mountains':'#152c0b','Rocky Mountain':'#398976','Yosemite':'#529e30','Carlsbad Caverns':'#5691b5','Denali':'#8370fc','Hot Springs':'#bc6bc9','Acadia':'#f3ad00','Yellowstone':'#fe7300','Great Basin':'#ff0bae','Zion':'#ff3536'}
def prepare(hp,db,target):
    data=sql(db,'''select "Year","Park Type (copy)","Park Type","Recreation Visitors","Park Name (group)" from @ order by 1,2''')
    years=defaultdict(Counter)
    roles={}
    for y,t,kind,v,g in data:
        if kind in PARKS:
            years[y][t]+=v
            roles[t]=kind
            assert g==(t if t in FOCUS else 'Others')
    rows=[]
    for y,tots in sorted(years.items()):
        pos=0
        for j,(name,val) in enumerate(tots.most_common()):
            if not j or val!=previous:pos=j+1
            previous=val
            rows.append((name,roles[name],str(y),y,int(val),pos,name if name in FOCUS else 'Other','Rank'))
    write_model(hp,target,'Park:t|Designation:t|Chronology:t|Year:i|Visitors:n|Place:n|Series:t|Scale:t',rows)
    return sorted(roles)
def render(e,info):
    n='National parks';opt='Highlight a Park'
    choose(e,opt,['(None)']+info)
    dimension(e,'Color',"IF [Parameters].[Highlight a Park]='(None)' THEN (IF [Series]='Other' THEN 'Zzz Background' ELSE [Series] END) ELSEIF [Park]<>[Parameters].[Highlight a Park] THEN 'Zzz Background' ELSEIF [Series]='Other' THEN 'Selected' ELSE [Series] END")
    dimension(e,'End name',"IF [Color]<>'Zzz Background' AND [Year]={ FIXED [Park]:MAX([Year]) } THEN CASE [Park] WHEN 'Great Smoky Mountains' THEN [Park]+CHAR(10)+' ' WHEN 'Yellowstone' THEN CHAR(10)+[Park] ELSE [Park] END END")
    dimension(e,'Full park',"[Park]+' '+[Designation]")
    e.set_field_format('Year','n0')
    e.set_field_format('Place','n0')
    e.set_field_format('Visitors','n#,##0')
    e.add_calculated_field('Date axis','[Year]',datatype='integer',role='dimension',field_type='quantitative',default_format='n0')
    x,y='Date axis','MIN(Place)'
    e.add_worksheet(n)
    e.configure_chart(n,'Line',columns=[x],rows=['Scale',y],detail='Park',label='ATTR(End name)',color='Color',color_map={**FOCUS,'Zzz Background':'#D1D1D1','Selected':'#000000'},tooltip=['ATTR(Full park)','ATTR(Designation)','SUM(Visitors)'])
    e.configure_custom_tooltip(n,[dict(field='ATTR(Full park)',bold=True,fontsize=12)]+[t for key,field in [('Year',x),('Visitors','SUM(Visitors)'),('Rank',y)] for t in (dict(text=('\n\n' if key=='Year' else '\n')+key+':\t',fontcolor='#787878'),dict(field=field,bold=True))])
    e.set_worksheet_rich_title(n,[dict(text="What are America's most popular National Parks?",fontname='Verdana',bold=True,fontsize=18,fontcolor='#000000',fontalignment='0'),dict(text='\nNational Parks ranked by number of visitors in a given year',fontname='Verdana',fontsize=14,fontalignment='0')])
    for value in [1925,1950,1975,2000,1,25,50,75]:
        is_year=value>100
        fname='Grid '+str(value)
        e.add_calculated_field(fname,str(value)+'.0',default_format='n0')
        label=str(value)+('' if is_year else 'st' if value==1 else 'th')
        line=e.add_reference_line(n,axis_field=x if is_year else y,value_field='MIN('+fname+')',formula='average',scope='per-table',label_type='custom',label=label,probability=None)
        e.configure_reference_line_style(n,line.split("'")[1],{'stroke-color':'#C7C7C7','line-visibility':'on','stroke-size':'1','color':'#888888','font-size':'8','text-align':'center' if is_year else 'left','vertical-align':'bottom' if is_year else 'center','background-color':'#ECECEC','fill-above':'#00000000','fill-below':'#00000000'})
    ax={'encodings':[{'attr':'space','class':'0','scope':s,'field':f,'min':str(a),'max':str(b),'reverse':q,'range-type':'fixed','field-type':'quantitative','type':'space'} for s,f,a,b,q in [('cols',x,1900,2030,'false'),('rows',y,-2.,101.,'true')]],
        'per_field':[dict(scope=s,field=f,attr='display',value='false') for s,f in [('cols',x),('rows',y)]]}
    clean(e,n,hide_gridlines=True,hide_zeroline=True,axis_style=ax,background_color='#ECECEC',
        header_formats=[dict(field='Scale',attr='width',value='21')],
        label_formats=[dict(field='Scale',attr=k,value=v) for k,v in [('text-orientation','-90'),('font-weight','bold'),('color','#000000'),('text-align','center')]],
        pane_mark_style={'size':'0.01','mark-labels-show':'true','mark-labels-line-first':'false','mark-labels-mode':'all','mark-markers-mode':'none','mark-labels-cull':'false'},
        panes_style=[dict(datalabel_style={'color-mode':'match','font-size':'7','font-family':'Verdana','vertical-align':'center','text-align':'right'})])
    def fill(y,w,h,c='#ECECEC',x=0):
        return box('empty',x,y,w,h,style={'background-color':c,'padding-top':'0','padding-bottom':'0','padding-left':'0','padding-right':'0'})
    def foot(words,left,width,align):
        return box('text',left,696,width,34,runs=[dict(text=words,font_alignment=align,font_color='#888888',font_size=8)])
    assemble(e,[fill(0,W,H),box('worksheet',12,9,776,664,name=n,show_title=True,fit='entire'),
        fill(693,773,1,'#C4C4C4',13),foot('Created by Andy Kriebel @VizWizBI for #WorkoutWednesday',12,440,'0'),
        foot('Source: National Park Service',484,306,'2'),box('paramctrl',18,598,160,59,parameter=opt,mode='compact',style={'background-color':'#ECECEC','border-color':'#BBBBBB','border-style':'solid','border-width':'1'})])


if __name__ == '__main__':
    build()
