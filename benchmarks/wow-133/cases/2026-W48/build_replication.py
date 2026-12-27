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


def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)

def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH=1400,800,'density'
INPUT=0
REQUIRED_PARAMS=["Batter","Batting side"]
ACTION_ONLY=["Batter"]

CONNECTION=dict(field_overrides={name:dict(role='dimension',field_type='quantitative') for name in ('pitch_x','pitch_y','hit_y','hr_y','zone_label_x','zone_label_y')})

def prepare(hp,db,target):
    import csv
    cols='player_name,stand,pitch_x,pitch_y,hit_y,hr_y,is_hit,is_ab,is_hr,zone,zone_label_x,zone_label_y,game_date,pitch_name'
    g=defaultdict(list)
    for original,*values in sql(db,'SELECT '+cols+' FROM @'):
        name=' '.join(reversed(original.split(', ')))
        g[name].append((original,*values))
    def order(name):
        a=g[name]
        return -sum(r[8] for r in a),-sum(r[6] for r in a)/sum(r[7] for r in a),name
    model=[]
    for j,hitter in enumerate(sorted(g,key=order)[:20],1):
        for ix,(original,s,x,y,v,w,h,a,r,z,lx,ly,day,pitch) in enumerate(g[hitter]):
            model.append((hitter,f'{j:02}   {hitter}',original,s,x,y,v,w,h,a,r,z,lx,ly,
                f'{day.month}/{day.day}/{day.year}',pitch,1,'N'+str(ix)))
    write_model(hp,target,'Hitter:t|Position:t|Original:t|Stand:t|pitch_x:n|pitch_y:n|hit_y:n|hr_y:n|Hits:i|AB:i|HR:i|Zone:i|zone_label_x:n|zone_label_y:n|Game date:t|Pitch name:t|Pitches:i|Pitch:t',model)
    with (ROOT/'inputs/article-media.csv').open(encoding='utf8') as f:media,=csv.DictReader(f)
    return media['png']


def render(e,info):
    bg='#0f121f';white='#ffffff';muted='#c0c2cf';gold='#f1ce63';amber='#f28e2b';transparent='#00000000'
    free(e,'Batter','Shohei Ohtani')
    e.add_parameter('Batting side',datatype='string',domain_type='list',default_value='All',allowed_values=['All','L','R'])
    dimension(e,'Active',"IF [Hitter]=[Parameters].[Batter] THEN 'Selected' ELSE 'Other' END")
    match=keep(e,'Selection',"[Hitter]=[Parameters].[Batter] AND ([Parameters].[Batting side]='All' OR [Stand]=[Parameters].[Batting side])")
    e.add_calculated_field('Batting average','IF SUM([AB])>0 THEN SUM([Hits])/SUM([AB]) END')
    e.set_field_format('Batting average','n.000')
    e.set_field_format('Pitches','n#,##0')
    e.add_background_image('pitch_x','pitch_y',info,left=-2,right=2,bottom=-1,top=2)
    def fmt(n,**settings):
        options=dict(hide_axes=True,hide_zeroline=True,hide_gridlines=True,hide_borders=True,hide_band_color=True,
                     background_color=bg,table_formats=[dict(attr='show-null-value-warning',value='false')],hide_reflines=True)
        clean(e,n,**dict(options,**settings))
    def enc(field,scope,low,high):
        return {'class':'0','field':field,'scope':scope,'type':'space','min':low,'max':high,'range-type':'fixed'}
    def coordinates(n,x,y,**kw):
        fmt(n,axis_style={'line-visibility':'off','stroke-size':'0','tick-color':'#00000000','encodings':[enc(x,'cols',-2,2),enc(y,'rows',-1,2)]},**kw)
    bar='Top hitters';v='SUM(HR)'
    dimension(e,'Row emphasis',"IF [Hitter]=[Parameters].[Batter] THEN 'Selected' ELSE 'Other' END")
    chart(e,'Players','Text',y=['Position'],label='Position',detail='Hitter',color='Row emphasis',color_map={'Selected':gold,'Other':muted})
    fmt('Players',label_formats=[dict(field='Position',display='false')],disable_tooltip=True,
        pane_cell_style={'font-size':'10','text-align':'left','vertical-align':'center'},pane_mark_style={'has-halo':'false'})
    chart(e,bar,'Bar',[v],['Position'],label=v,detail='Hitter',color='Active',color_map={'Selected':gold,'Other':'#616473'})
    e.configure_custom_label(bar,[dict(field=v,fontsize=10,fontcolor=muted,bold=True)])
    fmt(bar,label_formats=[dict(field='Position',display='false')],axis_style={'line-visibility':'off','stroke-size':'0','tick-color':'#00000000','encodings':[enc(v,'cols',0,72)]},disable_tooltip=True,
        pane_mark_style={'size':'0.44','mark-labels-show':'true','mark-labels-cull':'false'},
        pane_datalabel_style={'text-align':'right','color-mode':'user','color':muted})
    x='pitch_x';y='pitch_y';d='Densities';hr='Homers';z='Averages'
    located=match+keep(e,'Located','NOT ISNULL([pitch_x]) AND NOT ISNULL([pitch_y])')
    e.add_worksheet(d)
    e.configure_layered_chart(d,columns=[x],rows=[y,'hit_y'],filters=located,panes=[
        dict(axis=y,mark_type='Heatmap',mark_style={'density-kernel-size':'3.8','density-intensity':'4.28','mark-transparency':'103'}),
        dict(axis='hit_y',mark_type='Heatmap',mark_style={'density-kernel-size':'7.5','density-intensity':'1.88','mark-transparency':'180'})])
    for ix,pal in enumerate(['gray_10_0','red_gold_10_0']):e.configure_density_palette(d,pal,pane_index=ix)
    coordinates(d,x,y,disable_tooltip=True)
    e.add_worksheet(hr)
    e.configure_layered_chart(hr,columns=[x],rows=['hr_y'],filters=located+keep(e,'Home run','[HR]=1'),panes=[
        dict(mark_type='Circle',tooltip=['ATTR(Game date)','ATTR(Pitch name)'],detail='Pitch',
            mark_style={'size':'0.62','mark-color':gold,'has-stroke':'true','stroke-color':bg})])
    e.configure_custom_tooltip(hr,[dict(text='Game Date: '),dict(field='ATTR(Game date)',bold=True),dict(text='\nPitch Name: '),dict(field='ATTR(Pitch name)',bold=True)],show_buttons=False)
    coordinates(hr,x,'hr_y',background_color=transparent)
    e.add_worksheet(z)
    zx,zy='zone_label_x','zone_label_y'
    e.configure_layered_chart(z,columns=[zx],rows=[zy],filters=located,panes=[
        dict(mark_type='Text',label='Batting average',labels=['SUM(Hits)','SUM(AB)'],tooltip=['MIN(Zone)'],
             mark_style={'mark-labels-cull':'false','mark-labels-show':'true','mark-color':white,'has-halo':'true'})])
    e.configure_custom_label(z,[dict(field='Batting average',fontsize=9,fontname='Tableau Bold',bold=True,fontcolor=white),dict(text='\n'),
            dict(field='SUM(Hits)',fontsize=8,fontcolor=white),dict(text=' / ',fontsize=8,fontcolor=white),dict(field='SUM(AB)',fontsize=8,fontcolor=white)])
    coordinates(z,zx,zy,background_color=transparent,disable_tooltip=True,pane_cell_style={'text-align':'center','vertical-align':'center'})
    def title(val,x0,y0,w,h,size=11,color=muted,bold=False):
        return box('text',x0,y0,w,h,runs=[dict(text=val,font_color=color,font_alignment='0',font_size=size,
                 font_name='Tableau Bold' if bold else 'Tableau Book',bold=bold)])
    def run(value,bind=False):return dict(font_color=white,bold=True,font_name='Tableau Bold',font_size=22,font_alignment='0',**({'parameter':value} if bind else {'text':value}))
    zones=[box('empty',0,0,W,H,style={'background-color':bg}),
           title('#WOW2026 Week 48  •  Layered Density',40,21,597,36,13,white,True),
           box('text',40,53,1110,51,runs=[run('Where Does '),run('Batter',True),run(' Do His Damage?')]),
           title('TOP 20 HR HITTERS   •   Click a player to select',40,113,426,27,11,muted,True),
           view('Players',40,146,181,622),view(bar,223,146,223,622),
           title("Catcher's view",498,113,288,27,11,muted,True),
           box('paramctrl',1040,70,152,56,mode='compact',parameter='Batting side',style={'background-color':bg}),
           *[view(n,494,144,441,630,style={'background-color':transparent}) for n in [d,hr,z]]]
    for name,expr,color,where in [('Pitches seen','SUM(Pitches)',white,154),('AVG','Batting average',amber,230),('Home runs','SUM(HR)',gold,309)]:
        chart(e,name,'Text',label=expr,filters=match,**(dict(label_extra=['SUM(Hits)','SUM(AB)']) if name=='AVG' else {}))
        if name=='AVG':
            spans=[dict(text='AVG   ',fontsize=11,fontcolor=muted),dict(field='SUM(Hits)',fontsize=11,fontcolor=muted),dict(text=' / ',fontcolor=muted),
                   dict(field='SUM(AB)',fontsize=11,fontcolor=muted)]
        else:spans=[dict(text=name.upper(),fontsize=11,fontcolor=muted,bold=True)]
        e.configure_custom_label(name,spans+[dict(text='\n'),dict(field=expr,fontsize=21,fontname='Tableau Bold',bold=True,fontcolor=color)])
        fmt(name,disable_tooltip=True,pane_cell_style={'text-align':'left','vertical-align':'center'})
        zones.append(view(name,1035,where,322,73))
    zones.append(title('HOW TO READ',1036,418,296,30,12,muted,True))
    for i,(col,lab) in enumerate([('#b9bbc4','Gray density   •   pitches seen'),(amber,'Orange density   •   hits'),(gold,'Circle   •   home run'),(white,'Label   •   zone AVG and H / AB')]):
        zones.extend([box('empty',1037,464+34*i,13,13,style={'background-color':col}),title(lab,1061,458+34*i,311,25,10,white)])
    zones.extend([title('Stronger color shows higher density. Each layer has its own scale. Compare shapes.',1036,595,316,67,10,muted),
        title('BASEBALL SAVANT   •   MLB ADVANCED MEDIA',1036,680,335,29,9,muted,True),
        title('2025 regular season  /  20 home run leaders',1036,710,328,27,9,muted),
        title('Challenge by Yusuke Nakanishi',1036,745,323,25,9,muted)])
    assemble(e,zones)
    for name in [bar,'Players']:route(e,name,'Hitter','Batter')


if __name__ == '__main__':
    build()
