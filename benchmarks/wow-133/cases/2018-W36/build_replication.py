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


def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)


W,H,DASH = 920,825,'NBA scoring leaders'
INPUT=0
ACTION_ONLY=["Band"]
REQUIRED_PARAMS=["Band"]

def prepare(hp,db,target):
    a=sql(db,'select "Player",count("PTS"),sum("PTS") from @ group by 1 order by 3 desc')
    info=[str(k)+'–'+str(k+4) for k in range(10,31,5)]
    rows=[]
    for j,(p,n,s) in enumerate(a,1):
        rows.append((p,n,int(s),s/n,info[max(0,min(4,int(s/n)//5-2))],(('\u00a0'*51 if j==9 else '')+str(j)+'  '+p+('\u00a0'*50 if j==10 else '')) if j<=10 else '',None,'X',j))
    from math import cos,sin,pi
    active=set(r[0] for r in sql(db,'select distinct "Player" from @ where "Season ID"=2018'))
    rows=[(*r,'Player',r[4]) for r in rows]
    for p,n,s in a:
        if p not in active:continue
        for j in range(66):
            angle=(j if j<=32 else 65-j)*pi/16
            radius=10.6 if j<=32 else 8.2
            rows.append(('Edge',n+cos(angle)*radius,None,None,'Ring','',float(s)+sin(angle)*radius*29,str(j).zfill(3),0,'0 '+p,'0 Ring'))
    for k,label in zip(range(10,31,5),info):
        poly=[(715,17980),(1667,17980),(1667,39900),(715,39900)]
        for rate,factor in [(k,1),(k+5,-1)]:
            out=[]
            for (x,y),(u,v) in zip(poly,poly[1:]+poly[:1]):
                s=factor*(y-rate*x);t=factor*(v-rate*u)
                if s>=0:out.append((x,y))
                if s*t<0:out.append((x+(u-x)*s/(s-t),y+(v-y)*s/(s-t)))
            poly=out
        for j,(x,y) in enumerate(poly):rows.append(('Band',round(x),None,None,label,'',float(y),str(j),0,'Band '+label,label))
    write_model(hp,target,'Person:t|Games:n|Total:i|Average:n|Bracket:t|Order label:t|Boundary:n|Corner:t|Counted:i|Shape id:t|Paint:t',rows)
    return info

def render(e,info):
    choose(e,'Band',['All']+info)
    dimension(e,'Names',"IF [Parameters].[Band]='All' THEN [Order label] ELSEIF [Bracket]=[Parameters].[Band] THEN [Person] ELSE '' END")
    dimension(e,'Color group',"IF [Parameters].[Band]='All' OR [Bracket]=[Parameters].[Band] THEN [Bracket] ELSE 'Other' END")
    n='Points by career';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['MIN(Games)'],rows=['MIN(Boundary)','MIN(Total)'],panes=[dict(axis='MIN(Boundary)',mark_type='Polygon',detail='Shape id',color='Paint',color_map=dict(zip(info+['0 Ring'],['#FFF2C2','#DBF0D2','#D1ECE9','#D6E5F4','#E5D5E8','#455466'])),path='Corner'),dict(axis='MIN(Total)',mark_type='Circle',detail='Person',color='Color group',label='ATTR(Names)',tooltip=['MIN(Average)','MIN(Counted)','ATTR(Bracket)'],color_map=dict(zip(info+['Other'],['#E1AD11','#58A649','#138F83','#3763A2','#682875','#C6CDD3'])),mark_style={'size':'1.05','mark-labels-show':'true','mark-labels-cull':'false'})])
    e.set_field_format('Games','n#,##0');e.set_field_format('Average','n0.0')
    e.configure_custom_tooltip(n,[dict(text='Points per game  /  '),dict(field='Paint',bold=True)],pane_index=0)
    e.configure_custom_tooltip(n,[dict(field='Person',bold=True),dict(text='\nGames: '),dict(field='MIN(Games)'),dict(text='   Points: '),dict(field='MIN(Total)'),dict(text='\nPoints per game: '),dict(field='MIN(Average)')],pane_index=1)
    style=[{'field':f,'scope':s,'type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':lo,'max':hi} for f,s,lo,hi in [('MIN(Games)','cols',715,1667),('MIN(Boundary)','rows',17980,39900),('MIN(Total)','rows',17980,39900)]]
    style[-1].update(fold='true',synchronized='true')
    clean(e,n,axis_style={'encodings':style,'per_field':[dict(field='MIN(Boundary)',scope='rows',attr='title',value='TOTAL POINTS'),dict(field='MIN(Games)',scope='cols',attr='title',value='GAMES')]},header_formats=[dict(field='MIN(Total)',attr='display',value='false')],pane_datalabel_style={'font-size':'7'})
    z=[text('TOP 50 NBA SCORING LEADERS',9,10,500,70,20,'#151515',bold=True),text('SELECT A POINTS-PER-GAME RANGE',520,4,380,31,10,bold=True),view(n,14,90,887,722)]
    for j,band in enumerate(info):
        legend='Band '+str(j)
        dimension(e,legend,"IF [Parameters].[Band]='"+band+"' THEN 'All' ELSE '"+band+"' END")
        chart(e,legend,'Text',label='Bracket',detail=legend,filters=[dict(column='Bracket',values=[band])])
        e.configure_custom_label(legend,[dict(field='Bracket',fontsize=10,fontcolor='#FFFFFF',bold=True)])
        clean(e,legend,hide_axes=True,disable_tooltip=True,background_color=['#B08811','#58A649','#138F83','#3763A2','#682875'][j])
        z.append(view(legend,516+79*(4-j),39,79,42))
    assemble(e,z)
    e.add_dashboard_action(DASH,'highlight',source_sheets=['Band '+str(j) for j in range(5)],target_sheets=[n],fields=['Bracket'],event_type='on-hover',caption='Highlight scoring bracket')
    for j in range(5):route(e,'Band '+str(j),'Band '+str(j),'Band')


if __name__ == '__main__':
    build()
