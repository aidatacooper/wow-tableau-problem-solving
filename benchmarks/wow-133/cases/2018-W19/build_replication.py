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


W,H,DASH = 1200,910,'Sales presentation'
AUTO=True
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    rows=[(s,n,g,float(v)) for s,n,g,v in sql(db,'select "State","Customer Name","Sub-Category","Sales" from @')]
    info=None
    write_model(hp,target,'State:t|Client:t|Product group:t|Sales:n',rows)
    return info

def render(e,info):
    money(e,'Sales')
    for name,field in [('Customer sales','Client'),('Sales by product','Product group')]:
        chart(e,name,'Bar',['SUM(Sales)'],[field],sort_descending='SUM(Sales)',sort_field=field,tooltip=['SUM(Sales)'])
        clean(e,name,hide_gridlines=True,header_formats=[dict(field=field,attr='color',value='#FFFFFF'),dict(field=field,attr='font-size',value='7')],background_color='#00567D',pane_cell_style={'color':'#FFFFFF'},axis_style={'per_field':[dict(field='SUM(Sales)',scope='cols',attr='color',value='#FFFFFF'),dict(attr='color',value='#FFFFFF')]},label_formats=[dict(field='SUM(Sales)',attr='color',value='#FFFFFF')],pane_mark_style={'mark-color':'#78C5BA','size':'0.98'})
    state_map(e,'State sales','SUM(Sales)')
    clean(e,'State sales',background_color='#00567D',pane_formats=[dict(attr='background-color',value='#00567D')],map_style=dict(washout=0,layers=dict.fromkeys('tab_base um_lcover tab_coastline pp2_line light_adm0_bnd light_adm0_lbl um_adm0_bnd um_adm0_lbl light_pp2_statebounds light_pp2_statelabels pp2_adminlabels pp2_statebounds pp2_statelabels countybounds countylabels zipbounds ziplabels tab_areabounds tab_arealabels tab_msabounds tab_msalabels background land water ocean world landcover_crop landcover_grass landcover_scrub landcover_wood national-park parks Coastline 9-dash-line 9-dash-line-casing Coastline admin-0-boundaries-bg-sub admin-0-boundaries-dispute-sub admin-0-boundaries-sub admin-0-label-1st-tier admin-0-label-2nd-tier admin-0-label-3rd-tier admin-0-label-4th-tier admin-0-label-5th-tier admin-0-label-6th-tier admin-1-boundaries-lg-parents admin-1-boundaries-lg-parents-bg admin-1-boundaries-md-parents admin-1-boundaries-md-parents-bg admin-1-boundaries-sm-parents admin-1-boundaries-sm-parents-bg admin-1-boundaries-supress admin-1-boundaries-supress-bg admin-1-label-1st-tier admin-1-label-2nd-tier admin-1-label-3rd-tier admin-1-label-4th-tier admin-1-label-5th-tier admin-1-label-6th-tier admin-1-label-7th-tier admin-1-label-8th-tier admin-1-label-9th-tier admin1-water-lines-usa-tableau us-admin-1-label-abbr-1st-tier us-admin-1-label-abbr-2nd-tier admin-0-boundary admin-1-boundary admin-0-boundary-bg admin-1-boundary-bg'.split(),False)),pane_mark_style={'has-stroke':'true','stroke-color':'#003750','mark-transparency':'255'},color_style={'field':'SUM(Sales)','palette':'teal_10_0'})
    e.configure_map_selection('State sales',tool='rectangle',lock_navigation=True,show_toolbar=False)
    for page in ['Customer sales','Sales by product','State sales']:
        e.set_worksheet_rich_title(page,[dict(text={'Sales by product':'Sub-Category Sales','Customer sales':'Customer Sales','State sales':'Sales by State'}[page],fontcolor='#FFFFFF',fontsize=12)])
    def ws(n,**kw):return dict(type='worksheet',name=n,show_title=True,style={'background-color':'#00567D'},fit='width' if n!='State sales' else 'entire',**kw)
    gap=dict(type='empty',weight=1,style={'margin-top':'0','margin-bottom':'0','margin-left':'0','margin-right':'0','padding-top':'0','padding-bottom':'0','padding-left':'0','padding-right':'0'})
    def space(side):
        e.add_worksheet(side)
        e.configure_chart(side,mark_type='Text',label='MIN(Sales)',filters=[dict(column='State',values=['__empty__'])])
        clean(e,side,hide_axes=True,background_color='#00567D')
        return dict(type='worksheet',name=side,show_title=False,fit='entire',weight=1,style=gap['style'])
    title=dict(type='text',text='BORING SALES DASHBOARD',fixed_size=50,font_size=15,font_color='#FFFFFF',style={'padding-left':'0','background-color':'#00567D'})
    pair=dict(type='container',direction='horizontal',fixed_size=400,children=[ws('Customer sales',fixed_size=300),ws('Sales by product')])
    core=dict(type='container',direction='vertical',fixed_size=750,children=[title,pair,ws('State sales',fixed_size=300)])
    center=dict(type='container',direction='vertical',fixed_size=600,children=[space('Upper'),core,space('Lower')])
    e.add_dashboard(DASH,4096,4096,layout=dict(type='container',direction='horizontal',sizing_mode='range',min_width=620,min_height=796,style={'background-color':'#00567D'},children=[space('Left'),center,space('Right')]))
    e.enable_automatic_phone_layout(DASH,400,worksheet_heights={'State sales':300,'Upper':None,'Lower':None,'Left':None,'Right':None})
    e.set_active_dashboard(DASH)


if __name__ == '__main__':
    build()
