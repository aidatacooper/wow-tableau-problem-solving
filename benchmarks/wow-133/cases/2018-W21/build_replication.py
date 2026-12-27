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


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


W,H,DASH = 600,600,'Cat emoji sales'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    tiers=['Bottom 3rd','Middle 3rd','Top 3rd']
    rows=[('Data',x,y,s,p,None,None,None,None,None) for x,y,s,p in sql(db,'select "lng","lat","Sales","Profit" from @')]
    for i in range(3):
        for j in range(3):
            rows.append(('Legend',None,None,None,None,tiers[i],tiers[j],'🙀😿😹😾😽😸😼😺😻'[3*i+j],i,'Sales'))
    write_model(hp,target,'Sequence:i|Hex:t|Longitude:n|Latitude:n|Sales:n|Profit:n|Sales tier:t|Profit tier:t|Cat:t|Vertical:i|Direction:t',[(j,*r) for j,r in enumerate(rows)])

def render(e,info):
    for k in ('Sales','Profit'):e.set_field_format(k,'c"$"#,##0.00')
    for k,name in zip('XY',['East','North']):e.add_calculated_field(name,'HEXBIN'+k+'([Longitude]/2,[Latitude]/2)*2')
    dimension(e,'Cell',"STR([East])+' / '+STR([North])")
    e.add_calculated_field('First row','{ FIXED [Cell] : MIN([Sequence]) }')
    for k in ['Sales','Profit']:
        e.add_calculated_field(k+' total','{ FIXED [Cell] : SUM(['+k+']) }')
        e.add_calculated_field(k+' once','IF [First row]=[Sequence] THEN ['+k+' total] END')
        for tag,val in [(' low',0.333333333),(' high',0.666666666)]:
            e.add_calculated_field(k+tag,'{ FIXED : PERCENTILE(['+k+' once],'+str(val)+') }')
        e.add_calculated_field(k+' class',f'IF [{k} total]<=[{k} low] THEN 0 ELSEIF [{k} total]<=[{k} high] THEN 1 ELSE 2 END')
    dimension(e,'Face','CASE [Sales class]*3+[Profit class] '+' '.join("WHEN "+str(j)+" THEN '"+v+"'" for j,v in enumerate('🙀😿😹😾😽😸😼😺😻'))+' END')
    e.add_calculated_field('Location','MAKEPOINT([North],[East])','spatial','measure','nominal')
    n='Cities';e.add_worksheet(n)
    e.configure_chart(n,mark_type='Map',geographic_field='Location',filters=[dict(column='Hex',values=['Data'])],
        map_layers=[dict(geometry='Location',mark_type='Text',mark_style={'has-halo':'false'},detail='Cell',label='Face',tooltip=['SUM(Sales)','SUM(Profit)','MIN(Sales class)','MIN(Profit class)'])])
    e.configure_custom_label(n,[dict(field='Face',fontsize=11)],pane_index=1)
    layer_ids=["9-dash-line","9-dash-line-casing","Coastline","admin-0-boundaries-bg-sub","admin-0-boundaries-dispute-sub","admin-0-boundaries-sub","admin-0-label-1st-tier","admin-0-label-2nd-tier","admin-0-label-3rd-tier","admin-0-label-4th-tier","admin-0-label-5th-tier","admin-1-boundaries-lg-parents","admin-1-boundaries-lg-parents-bg","admin-1-boundaries-md-parents","admin-1-boundaries-md-parents-bg","admin-1-boundaries-sm-parents","admin-1-boundaries-sm-parents-bg","admin-1-boundaries-supress","admin-1-boundaries-supress-bg","admin-1-label-1st-tier","admin-1-label-2nd-tier","admin-1-label-3rd-tier","admin-1-label-4th-tier","admin-1-label-5th-tier","admin-1-label-6th-tier","admin-1-label-7th-tier","admin-1-label-8th-tier","admin-1-label-9th-tier","admin1-water-lines-usa-tableau","landcover_crop","landcover_grass","landcover_scrub","landcover_wood","parks","us-admin-1-label-abbr-1st-tier","us-admin-1-label-abbr-2nd-tier","us-admin-1-label-abbr-3rd-tier","background","land","base","water","waterway","background_color","landuse"]
    outline={k:k=='Coastline' or k.startswith('admin-1-boundaries') for k in layer_ids}
    enc=[]
    for f,s,lo,hi in [('Longitude (generated)','cols',-14249477.54,-7386450.09),('Latitude (generated)','rows',898108.42,6937572.55)]:
        enc.append({'field':f,'scope':s,'class':'0','projection':'EPSG:3857','range-type':'fixed','min':str(lo),'max':str(hi)})
    clean(e,n,hide_axes=True,hide_zeroline=True,hide_gridlines=True,hide_borders=True,disable_tooltip=True,
          map_style=dict(map_style='light',washout=0,layers=outline),axis_style={'encodings':enc},pane_cell_style={'font-size':'10','text-align':'center','vertical-align':'center'},panes_style=[dict(mark_style={'mark-transparency':'0'}),dict(mark_style={'has-halo':'false'})])
    n='Key';e.add_worksheet(n)
    for label in ['Key X','Key Y']:e.add_calculated_field(label,'0')
    e.configure_chart(n,mark_type='Text',columns=['Profit tier','MIN(Key X)'],rows=['Direction','Sales tier','MIN(Key Y)'],label='Cat',tooltip=['MIN(Vertical)'],filters=[dict(column='Hex',values=['Legend'])])
    e.set_computed_sort(n,'Sales tier','MIN(Vertical)')
    e.configure_custom_label(n,[dict(field='Cat',fontsize=11)])
    clean(e,n,axis_style={'per_field':[{'field':v,'scope':ax,'attr':'display','value':'false','class':'0'} for v,ax in [('MIN(Key X)','cols'),('MIN(Key Y)','rows')]]},hide_gridlines=True,hide_borders=True,hide_band_color=True,disable_tooltip=True,
        table_formats=[dict(scope='rows',attr='band-size',value='0')],
        header_formats=[dict(scope='rows',attr='band-color',value='#ffffff'),dict(field='Direction',width='18'),dict(field='Sales tier',width='56'),dict(field='Profit tier',height='32')],
        label_formats=[dict(field='Direction',text_orientation='-90',color='#d37295',font_size='9',font_weight='bold'),
                       dict(field='Sales tier',font_size='7',text_align='right'),dict(field='Profit tier',font_size='7',text_align='center',vertical_align='bottom')],
        pane_cell_style={'text-align':'center','vertical-align':'center','font-size':'11'},pane_mark_style={'has-halo':'false'})
    def word(s,x,y,w,h,size,color='#222222',**kw):
        return box('text',x,y,w,h,runs=[dict(text=s,font_size=size,font_color=color,font_alignment='1',**kw)])
    tiled=box('container',12,83,576,479,direction='vertical',children=[dict(type='worksheet',name='Cities',fit='entire',show_title=False)])
    legend=box('container',12,398,199,163,direction='vertical',children=[dict(type='container',direction='horizontal',fixed_size=22,children=[dict(type='text',fixed_size=74,text=' '),dict(type='text',runs=[dict(text='Profit',font_color='#d37295',font_size=9,font_alignment='1')])]),dict(type='worksheet',name='Key',fit='entire',show_title=False)])
    footer=box('text',0,564,600,32,runs=[dict(text='#WorkoutWednesday - Week 21   |   Designed by: ',font_color='#555555',font_size=9,font_alignment='1'),dict(text='@LukeStanke',font_size=9,font_color='#d37295',font_alignment='1')])
    assemble(e,[text(' ',0,0,W,H,1),tiled,word('Sales and Profit',0,15,600,39,18,'#d37295',bold=True),
        word('As Cat Emojis',0,49,600,28,11),legend,footer])


if __name__ == '__main__':
    build()
