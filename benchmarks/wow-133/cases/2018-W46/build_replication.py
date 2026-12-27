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


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]


W,H,DASH=800,700,'age profile'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    rows=[]

    for s,o,y,v,u,w in sql(db,'select * from @ order by 3'):

        for k,t in [('Under 18',u),('65+',w)]:rows.append((s,o,str(y),y,k,t,v,w-u))
    write_model(hp,target,'Sex:t|Origin:t|Year key:t|Year value:i|Age:t|Population:i|Total:i|Gap:i',rows)

def render(e,info):
    x='MIN(Year value)'
    e.add_calculated_field('Share','SUM([Population])/SUM([Total])',default_format='p0.0%')
    e.set_field_format('Year value','n0')
    e.set_field_format('Total','n#,##0')
    e.add_calculated_field('Origin row',"IF [Origin]='Total' THEN 'Both' ELSEIF [Origin]='Not Hispanic' THEN 'Non-Hispanic' ELSE [Origin] END",datatype='string',role='dimension')
    e.add_calculated_field('First crossing','WINDOW_MIN(IF MIN([Gap])>0 THEN MIN([Year value]) END)',table_calc='Table',default_format='n0')
    test="MIN([Age])='65+' AND MIN([Year value])=WINDOW_MIN(IF MIN([Gap])>0 THEN MIN([Year value]) END)"
    e.add_calculated_field('Marker',"IF "+test+" THEN 'Cross' ELSE MIN([Age]) END",datatype='string',role='measure',table_calc='Table')
    e.add_calculated_field('Ends',"IF FIRST()=0 OR LAST()=0 OR "+test+" THEN [Share] END",table_calc='Table',default_format='p0.0%')
    e.add_calculated_field('Left space','WINDOW_MIN(MIN([Year value]))-11',table_calc='Table')
    e.add_calculated_field('Right space','WINDOW_MAX(MAX([Year value]))+11',table_calc='Table')
    n='Age profile';e.add_worksheet(n)
    colors={'Under 18':'#3B6A9C','65+':'#E85839'}
    e.set_datasource_color_palette('Age',colors)
    e.set_datasource_color_palette('Marker',dict(colors,Cross='#000000'))
    calcs=['Marker','Ends','First crossing','Left space','Right space']
    e.configure_layered_chart(n,columns=['Sex',x],table_calc_overrides={k:[dict(ordering_type='Field',ordering_field='Year key')] for k in calcs},rows=['Origin row','Share','Ends'],panes=[
        dict(axis='Share',mark_type='Line',path='Year key',label='Share',mark_style={'mark-labels-mode':'line-ends','mark-labels-cull':'false','mark-labels-line-first':'true','mark-labels-line-last':'true','mark-labels-show':'true'},color='Age',color_map=colors,tooltip=['MIN(Total)','Share','First crossing','Left space','Right space']),
        dict(axis='Ends',mark_type='Circle',detail='Year key',detail_extra=['Age'],color='Marker',color_map=dict(colors,Cross='#000000'),tooltip=['MIN(Total)','Ends'],mark_style={'size':'0.70','mark-labels-show':'false'})])
    for j in (0,1):
        e.configure_custom_tooltip(n,[dict(field='Year key',bold=True),dict(text='   /   '),dict(field='Sex'),dict(text='   /   '),dict(field='Origin row'),dict(text='\nTotal population: '),dict(field='MIN(Total)'),dict(text='\n'),dict(field='Age'),dict(text=': '),dict(field='Ends' if j else 'Share',bold=True)],pane_index=j)
    for f,which,tone,line in [('Left space','min','#00000000','none'),('Right space','max','#00000000','none'),(x,'min','#DEDEDE','dotted'),(x,'max','#DEDEDE','dotted'),('First crossing','min','#737373','dashed')]:
        r=e.add_reference_line(n,axis_field=x,value_field=f,scope='per-cell',formula=which,label_type='value' if f=='First crossing' else 'none')
        e.configure_reference_line_style(n,r.split("'")[1],{'stroke-color':tone,'stroke-size':'1','line-pattern-only':line,'vertical-align':'bottom','text-align':'right','font-size':'9','color':'#555555'})
    clean(e,n,hide_gridlines=True,hide_zeroline=True,hide_table_dividers=False,
        table_dividers=[dict(scope='rows',stroke_color='#C8C8C8',line_pattern='solid',div_level='1'),dict(scope='cols',line_visibility='off')],
        panes_style=[dict(datalabel_style={'color-mode':'match','font-size':'8','font-family':'Tableau Medium'}),{}],
        header_formats=[dict(field='Origin row',attr='width',value='23')],
        label_formats=[dict(field='Origin row',attr='text-orientation',value='-90')]+[dict(field=k,attr=a,value=v) for k in ['Origin row','Sex'] for a,v in [('font-family','Tableau Medium'),('font-size','9'),('text-align','center'),('vertical-align','center')]],
        axis_style={'encodings':[{'field':x,'scope':'cols','major-origin':'2016','major-spacing':'44','type':'space','attr':'space','class':'0','field-type':'quantitative','domain-expand':'false'}]+[{'field':f,'scope':'rows','type':'space','attr':'space','class':'0','field-type':'quantitative',**({'fold':'true','synchronized':'true'} if f=='Ends' else {})} for f in ['Share','Ends']],'per_field':[dict(field=f,scope='rows',attr='display',value='false') for f in ('Share','Ends')]+[dict(field=x,scope='cols',attr='title',value=' ')]})
    assemble(e,[text(' ',0,0,800,700,1),text('America’s Aging Population',90,10,620,45,20,'#333333',bold=True),text('When will',190,50,105,37,14),text('older adults',291,50,123,37,14,'#E85839'),text('outnumber',410,50,116,37,14),text('children?',521,50,94,37,14,'#3B6A9C'),view(n,12,91,776,598),text('DATA SOURCE: US CENSUS BUREAU      ●●●●      DESIGNED BY: ANDY KRIEBEL   |   @VIZWIZBI',35,662,730,32,9)])


if __name__ == '__main__':
    build()
