"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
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


W,H,DASH=600,1000,'city profit'
INPUT=0
REQUIRED_PARAMS=["Sort by"]

def prepare(hp,db,target):
    a=sql(db,'select "State","City","Sub-Category",sum("Profit") from @ group by 1,2,3')
    codes='AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split()
    states='Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|District of Columbia|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming'.split('|')
    names=dict(zip(states,codes));g=Counter()
    for s,c,k,v in a:g[c+', '+names[s]]+=v
    idx={k:j for j,k in enumerate(sorted(g))}
    write_model(hp,target,'State:t|Place:t|Sub-Category Profit:t|Profit:n|Overall:n|Position:i|City:t|Sign:t',[(s,t,k,v,g[t],idx[t],c,'Gain' if g[t]>=0 else 'Loss') for s,c,k,v in a for t in [c+', '+names[s]]])

def render(e,info):
    choose(e,'Sort by',['Profit desc','Profit asc','A-Z','Z-A'])
    e.add_calculated_field('Sort key',"CASE [Parameters].[Sort by] WHEN 'A-Z' THEN -[Position] WHEN 'Z-A' THEN [Position] WHEN 'Profit asc' THEN -[Overall] ELSE [Overall] END")
    e.set_field_format('Profit','*"$"#,##0;-"$"#,##0')
    e.set_field_geographic_role('City','city')
    e.set_datasource_color_palette('Sign',{'Gain':'#ffffff','Loss':'#000000'})
    p='SUM(Profit)';bg='#767676';sub='#898989';white='#ffffff'
    n='Map';c='City State Profit';h='CityState Tooltip';l='Line';k='Sub-Category Profit'
    state_map(e,n,None,map_layers=[
         dict(name='State profit',mark_type='Multipolygon',color=p,map_fields=['State'],has_stroke=True,stroke_color='#262626'),
         dict(name='City profit',mark_type='Circle',color='Sign',size=p,detail='City',tooltip=['ATTR(Place)'],mark_size_value='2',has_stroke=True,stroke_color='#1b1b1b')])
    layout=dict(hide_gridlines=True,hide_zeroline=True,hide_borders=True,hide_band_color=True,background_color=bg)
    def fmt(n,**opts): clean(e,n,**{**layout,**opts})
    tones=dict(field=p,palette='orange_blue_diverging_10_0',center=0)
    fmt(n,color_style=tones,size_style=dict(field=p,type='centersize',min_size=0,max_size=1),
        pane_formats=[dict(attr='background-color',value=bg)],map_style=dict(washout=0,layers=dict.fromkeys('tab_base um_lcover tab_coastline pp2_line light_adm0_bnd light_adm0_lbl um_adm0_bnd um_adm0_lbl light_pp2_statebounds light_pp2_statelabels pp2_adminlabels pp2_statebounds pp2_statelabels countybounds countylabels zipbounds ziplabels tab_areabounds tab_arealabels tab_msabounds tab_msalabels background land water ocean world landcover_crop landcover_grass landcover_scrub landcover_wood national-park parks Coastline 9-dash-line 9-dash-line-casing Coastline admin-0-boundaries-bg-sub admin-0-boundaries-dispute-sub admin-0-boundaries-sub admin-0-label-1st-tier admin-0-label-2nd-tier admin-0-label-3rd-tier admin-0-label-4th-tier admin-0-label-5th-tier admin-0-label-6th-tier admin-1-boundaries-lg-parents admin-1-boundaries-lg-parents-bg admin-1-boundaries-md-parents admin-1-boundaries-md-parents-bg admin-1-boundaries-sm-parents admin-1-boundaries-sm-parents-bg admin-1-boundaries-supress admin-1-boundaries-supress-bg admin-1-label-1st-tier admin-1-label-2nd-tier admin-1-label-3rd-tier admin-1-label-4th-tier admin-1-label-5th-tier admin-1-label-6th-tier admin-1-label-7th-tier admin-1-label-8th-tier admin-1-label-9th-tier admin1-water-lines-usa-tableau us-admin-1-label-abbr-1st-tier us-admin-1-label-abbr-2nd-tier admin-0-boundary admin-1-boundary admin-0-boundary-bg admin-1-boundary-bg'.split(),False)),panes_style=[{},dict(mark_style={'mark-transparency':'203'}),dict(mark_style={'mark-transparency':'237','has-halo':'false'})])
    e.configure_map_selection(n,tool='rectangle',lock_navigation=True,show_toolbar=False)
    def money_tip(w,parts,idx=0):e.configure_custom_tooltip(w,parts,pane_index=idx,show_buttons=False)
    tx=[dict(field='State',bold=True),dict(text='\nProfit:       '),dict(field=p,bold=True)]
    money_tip(n,tx,1)
    money_tip(n,[dict(field='ATTR(Place)',bold=True),dict(text='\n')]+tx,2)
    chart(e,c,'Bar',[p],['Place'],label=p,sort_descending='MIN(Sort key)',sort_field='Place')
    def dimstyle(k):return [dict(field=k,attr='color',value=white),dict(field=k,attr='font-size',value='9')]
    hide={'per_field':[dict(field=p,scope='cols',attr='display',value='false')]}
    fmt(c,axis_style=hide,header_formats=[dict(field='Place',attr='width',value='140')],label_formats=dimstyle('Place'),cell_formats=[dict(field='Place',height='20')],
        pane_mark_style={'mark-color':white,'has-stroke':'true','stroke-color':'#000000','mark-labels-cull':'true','mark-labels-show':'true'},
        pane_datalabel_style={'font-size':'9','color':white,'color-mode':'user'})
    chart(e,h,'Text',y=['Place'],label='Place',label_extra=[p])
    e.configure_custom_label(h,[dict(field='Place',fontcolor=white,fontsize=14,bold=True),dict(text='\nProfit:      ',fontsize=12,fontcolor=white),dict(field=p,fontsize=12,bold=True,fontcolor=white)])
    fmt(h,cell_formats=[dict(field='Place',height='75'),dict(width='300')],label_formats=[dict(field='Place',display='false')],pane_cell_style={'text-align':'left','vertical-align':'top','color':white},pane_datalabel_style={'text-align':'left','vertical-align':'top','color':white})
    e.add_calculated_field('Rule',"'"+'▪ '*37+"'",datatype='string',role='dimension')
    chart(e,l,'Text',label='Rule')
    fmt(l,background_color=sub,cell_formats=[dict(width='300',height='9')],pane_cell_style={'text-align':'center','vertical-align':'center','font-size':'7','color':white})
    e.add_worksheet(k);e.configure_chart(k,'Bar',[p],[k],label=p,color=p,sort_descending=p,sort_field=k)
    fmt(k,cell_formats=[dict(field=k,height='18')],color_style=tones,axis_style=hide,background_color=sub,hide_row_field_labels=False,
        label_formats=dimstyle(k),header_formats=[dict(field=k,attr='width',value='160'),dict(attr='height-header',value='28')],
        pane_datalabel_style={'font-size':'8','color-mode':'auto'},pane_mark_style={'mark-labels-cull':'true','mark-labels-show':'true'})
    e.set_field_label_style(k,color=white,font_size=12,font_family='Tableau Bold',alignment='left')
    for w in (h,l,k):e.set_window_state(w,zoom_entire_view=True)
    v=[]
    for sheet,ht in [(h,75),(l,9),(k,350)]:
        if v:v.append(dict(text='\n'))
        v.append(dict(sheet=dict(name=sheet,filter_fields=['Place'],maxwidth=300,maxheight=ht)))
    money_tip(c,v)
    def title(txt,x,y,w,b,sz=10,bold=False,italic=False):
        return box('text',x,y,w,b,runs=[dict(text=txt,font_size=sz,font_name='Tableau Bold' if bold else 'Tableau Book',font_alignment='0',font_color=white,bold=bold,italic=italic)])
    zones=[box('empty',0,0,600,1000,style={'background-color':bg}),
        title('PROFIT: Where? and What?',8,20,560,44,22,True),title('Using a parameter for different sort options',8,64,560,22,10,True),
        title('Click the map to filter by state',8,96,562,28,10,True,True),
        view(n,44,160,512,303),view(c,8,490,584,456,'width'),
        dict(control('Sort by',434,432,154,49),style={'background-color':bg}),
        title('#WorkoutWednesday2019 Week 11',8,955,224,36,8),
        title('Data | Superstore',253,955,145,36,8),title('By: Lorna_Eden',456,955,105,36,8),title('WoW',560,955,40,36,9,True)]
    assemble(e,zones)
    e.add_dashboard_action(DASH,'filter',source_sheet=n,target_sheet=c,fields=['State'],caption='Select state')

if __name__=='__main__':build()
