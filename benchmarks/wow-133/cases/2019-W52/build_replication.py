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


def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)

def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH=1400,800,'free throws'
INPUT=0
REQUIRED_PARAMS=["Hover shot","Streak basis"]
ACTION_ONLY=["Hover shot","Streak basis"]

def prepare(hp,db,target):
    from itertools import groupby
    a=sql(db,'select * from @ order by 1,2')
    rows=[];total=0
    for r,g in groupby(a,lambda x:x[0]):
        seq=[f for j,n,f in g]
        total+=sum(seq)
        streak={0:0,1:0}
        for v,run in groupby(seq):streak[v]=max(streak[v],len(list(run)))
        reported=max([len(list(run)) for v,run in groupby(seq[1:]) if v==1] or [0])
        for j,v in enumerate(seq,1):
            rows.append((str(r).zfill(2),j,str(j),v,sum(seq[:j])/j,sum(seq)/70,total/(r*70),streak[1],streak[0],.7,'Goal' if sum(seq)>=49 else 'Below',reported))
    write_model(hp,target,'Round:t|Attempt:i|Ball:t|Made:i|Running:n|Accuracy:n|Combined:n|Makes:i|Misses:i|Goal:n|Status:t|Chart makes:i',rows)
    return total

def render(e,info):
    free(e,'Hover shot','Start')
    e.add_parameter('Streak basis',datatype='string',domain_type='list',allowed_values=['All 70 shots','Published chart'],default_value='All 70 shots')
    e.add_calculated_field('Made streak',"IF [Parameters].[Streak basis]='All 70 shots' THEN [Makes] ELSE [Chart makes] END")
    dimension(e,'Shot key','RIGHT("00"+[Ball],3)')
    dimension(e,'Round label','STR(INT([Round]))')
    e.add_calculated_field('Round number','INT([Round])')
    e.add_calculated_field('Focus',"IF [Shot key]=[Parameters].[Hover shot] OR ([Parameters].[Hover shot]='Start' AND [Attempt]=70) THEN [Running] END")
    e.add_calculated_field('Active label','IF [Shot key]=[Parameters].[Hover shot] THEN [Running] END',default_format='p0.0%')
    e.add_calculated_field('Running detail','[Running]',default_format='p0.0%')
    for k in ['Running','Focus','Accuracy','Combined','Goal']:e.set_field_format(k,'p0.0%')
    pal={'Goal':'#EF5356','Below':'#7B7070'}
    e.set_datasource_color_palette('Status',pal)
    e.add_calculated_field('Overall result','AVG([Made])')
    e.set_field_format('Overall result','p0.0%')
    chart(e,'Overall percentage','Text',label='Overall result')
    e.configure_custom_tooltip('Overall percentage',[dict(text='Free Throw Percentage:\t'),dict(field='Overall result')])
    e.configure_custom_label('Overall percentage',[dict(field='Overall result',fontsize=26,bold=True)])
    clean(e,'Overall percentage',hide_axes=True,pane_cell_style={'text-align':'left'})
    gray='#666060';red='#ED4D51'
    children=[text(' ',0,0,W,H,1),text('70 for',23,20,112,60,27,gray),text('70%',133,20,98,60,27,red,bold=True),
              text('If I shot 70 free throws, on 10 separate occasions, can I average',23,69,488,38,12,gray),text('70% accuracy?',505,69,130,38,12,red,bold=True),
              text('Free Throw Percentage',23,146,190,42,12,gray),view('Overall percentage',25,227,190,57),text(f'{info} / 700',23,278,86,32,12,gray)]
    def scale(f,scope,lo,hi,unit,second=False):
        return {'field':f,'scope':scope,'attr':'space','type':'space','field-type':'quantitative','class':'0','range-type':'fixed','min':lo,'max':hi,'major-origin':'0','major-spacing':str(unit),**({'synchronized':'true','fold':'true'} if second else {})}
    def axes(x,a,b,title,shot=False):
        return dict(encodings=[scale(x,'cols',-4 if shot else 0,75 if shot else 11,10 if shot else 1),scale(a,'rows',-.05 if shot else -.12,1.05 if shot else 1.1,.25),scale(b,'rows',-.05 if shot else -.12,1.05 if shot else 1.1,.25,True)],
            per_field=[dict(field=f,scope=scope,attr=att,value=v) for f,scope,att,v in [(b,'rows','display','false'),(x,'cols','title',' ' if shot else 'Round'),(a,'rows','title',title),(a,'rows','font-size','7' if shot else '8'),(x,'cols','font-size','6' if shot else '8')]])
    for j,k in enumerate(['Accuracy','Combined']):
        n=['Free Throw Percentage by Round','Running Free Throw Percentage'][j]
        e.add_calculated_field(k+' point','['+k+']',default_format='p0.0%')
        a='MIN('+k+')';b='MIN('+k+' point)';x='MIN(Round number)'
        e.add_calculated_field(k+' made','ROUND([Accuracy]*70)' if j==0 else 'ROUND([Combined]*INT([Round])*70)')
        e.add_calculated_field(k+' attempts','70' if j==0 else 'INT([Round])*70')
        e.add_calculated_field(k+' endpoint',"IF [Round]='01' OR [Round]='10' THEN ["+k+"] END",default_format='p0.0%')
        for suffix in [' made',' attempts']:e.set_field_format(k+suffix,'n#,##0')
        tt=['MIN('+k+' made)','MIN('+k+' attempts)','ATTR(Round label)']
        e.add_worksheet(n)
        e.configure_layered_chart(n,columns=[x],rows=[a,b],panes=[
            dict(axis=a,mark_type='Line',path='Round',tooltip=tt,mark_style={'mark-color':'#E1DFDE','size':'0.61'}),
            dict(axis=b,mark_type='Circle',detail='Round',tooltip=tt,label='MIN('+k+' endpoint)',mark_style={'mark-color':'#7B7070','size':'0.98','mark-labels-show':'true','mark-labels-cull':'false'},**(dict(color='Status') if j==0 else {}))])
        clean(e,n,hide_gridlines=True,hide_zeroline=True,axis_style=axes(x,a,b,'Free Throw %' if j==0 else 'Running Free Throw %'),
            label_formats=[dict(field=a,attr='text-format',value='p0%')],panes_style=[{},dict(datalabel_style={'font-size':'8','color':'#666666'})])
        prefix='Running ' if j else ''
        for idx,axis in enumerate([a,b]):
            e.configure_custom_tooltip(n,[dict(text='Round '),dict(field=tt[2],bold=True),dict(text='\n'+prefix+'Made Shots:\t'),dict(field=tt[0]),dict(text='\n'+prefix+'Attempted Shots:\t'),dict(field=tt[1]),dict(text='\n'+prefix+'Free Throw Percentage:\t'),dict(field=axis,bold=True)],pane_index=idx)
        x0=252+j*575
        children.extend([text(n,x0+13,146,280,42,12,gray),view(n,x0,187,546,175)])
    n='Shot by shot';e.add_worksheet(n)
    e.add_calculated_field('Hits','ROUND([Running]*[Attempt])')
    e.set_field_format('Hits','n#,##0')
    a='MIN(Running)';b='MIN(Focus)';x='MIN(Attempt)'
    e.configure_layered_chart(n,columns=['Round',x],rows=[a,b],panes=[
        dict(axis=a,mark_type='Line',path='Shot key',color='Status',tooltip=['MIN(Goal)','MIN(Hits)','MIN(Running detail)','ATTR(Round label)'],mark_style={'size':'0.66','mark-transparency':'150'}),
        dict(axis=b,mark_type='Circle',detail='Shot key',tooltip=['MIN(Hits)','MIN(Running detail)','ATTR(Round label)'],label='MIN(Active label)',color='Status',mark_style={'mark-labels-show':'true','mark-labels-cull':'false','size':'0.98'})])
    for j in (0,1):
        e.configure_custom_tooltip(n,[dict(text='Round '),dict(field='ATTR(Round label)',bold=True),dict(text='\nRunning Made Shots:\t'),dict(field='MIN(Hits)'),dict(text='\nRunning Attempted Shots:\t'),dict(field='MIN(Attempt)'),dict(text='\nRunning Free Throw Percentage:\t'),dict(field='MIN(Running detail)')],pane_index=j)
    ref=e.add_reference_line(n,axis_field=a,value_field='MIN(Goal)',formula='min',label_type='none')
    e.configure_reference_line_style(n,ref.split("'")[1],{'stroke-color':'#989898','line-pattern-only':'dotted','stroke-size':'1'})
    dividers=[dict(scope='cols',stroke_color='#E2E2E2',line_pattern='solid',div_level='1'),dict(scope='rows',line_visibility='off')]
    clean(e,n,hide_gridlines=True,hide_zeroline=True,hide_table_dividers=False,table_dividers=dividers,
        axis_style=axes(x,a,b,'Free Throw Percentage',True),label_formats=[dict(field='Round',attr='display',value='false'),dict(field=a,attr='text-format',value='p0%')],
        panes_style=[{},dict(datalabel_style={'font-size':'8','vertical-align':'top','font-family':'Tableau Light'})])
    children.extend([text('Running Free Throw Percentage by Round',17,394,346,42,12,gray),view(n,1,438,1373,253)])
    for j,k in enumerate(['Made streak','Misses']):
        f='MIN('+k+')';name=['Makes','Misses'][j]
        chart(e,name,'Bar',['Round',f],label=f,axis_fixed_range=dict(field=f,scope='cols',min=0,max=17.5 if not j else 8.25))
        clean(e,name,hide_axes=True,hide_zeroline=True,disable_tooltip=True,hide_table_dividers=False,table_dividers=dividers,label_formats=[dict(field='Round',attr='display',value='false')],
            pane_datalabel_style={'text-align':'right','font-size':'8','color':'#777777'},pane_mark_style={'mark-color':'#B9B9B9','mark-labels-show':'true','mark-labels-cull':'false','size':'0.10'})
        children.extend([view(name,83,675+50*j,1291,50),text('Longest '+('Made' if j==0 else 'Miss')+' Streak',82,681+50*j,121,18,8,gray)])
    assemble(e,children)
    route(e,n,'Shot key','Hover shot','on-hover')


if __name__ == '__main__':
    build()
