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


W,H,DASH=1200,800,'events'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    a=sql(db,'select event_id_cnty,event_date,actor1,location,latitude,longitude,notes,event_type from @ order by 2,1')
    rows=[(str(i),t.to_date(),str(t.year),k or 'Unknown',city,float(y),float(x),str(z)[:200]+('…' if len(str(z))>200 else ''),str(z),kind) for i,t,k,city,y,x,z,kind in a]
    ranks={k:i for i,k in enumerate(sorted(set((r[1],r[0]) for r in rows)))}
    rows=[(*r,ranks[r[1],r[0]]) for r in rows]
    write_model(hp,target,'Event:t|Date key:d|Period:t|Actor:t|Location:t|Latitude:n|Longitude:n|Brief:t|Details:t|Type:t|Sequence:i',rows)
    return sorted({r[2] for r in rows})

def render(e,info):
    import csv
    with inputs()[1].open(encoding='utf8',newline='') as f:assets={row['key']:row['base64'] for row in csv.DictReader(f)}
    colors=dict(zip(info,['#acb0b1','#8b9598','#ffbf87','#ff7f0e']))
    shapes={k:('plus' if k=='2018' else ':filled/circle') for k in info}
    e.set_datasource_color_palette('Period',colors)
    e.set_field_format('Date key','dM/d/yyyy')
    e.add_calculated_field('Pin','MAKEPOINT([Latitude],[Longitude])','spatial','measure','nominal')
    e.add_calculated_field('Incidents','COUNTD([Event])',datatype='integer')
    e.set_field_format('Incidents','n#,##0')
    period='Period'
    d,t,m,b,r,p,v,g,h='Date range','Actor count','Locations','Annual events','Recent','Parties','Involvement','Where','Guide'
    def tip(n,runs,ix=0):
        e.configure_custom_tooltip(n,runs,pane_index=ix,show_buttons=False)
    def style(n,align='center',vert='center',**kw):
        options=dict(hide_gridlines=True,hide_zeroline=True,hide_borders=True,hide_band_color=True,hide_axes=True,
                     pane_cell_style={'text-align':align,'vertical-align':vert},pane_datalabel_style={'text-align':align,'vertical-align':vert})
        clean(e,n,**dict(options,**kw))
    def card(n,fields,runs,align='center',vert='center',hide=True,filters=None,**kw):
        chart(e,n,'Text',label=fields[0],label_extra=fields[1:],filters=filters,**kw)
        e.configure_custom_label(n,runs)
        style(n,align,vert,disable_tooltip=hide)
    def label(k,sz=9,bold=False,col='#353535'):
        return dict(field=k,fontsize=sz,fontcolor=col,bold=bold)
    def literal(s,sz=9,bold=False,col='#353535'):
        return dict(text=s,fontsize=sz,fontcolor=col,bold=bold)
    nl=dict(text='\n')
    a,z='MIN(Date key)','MAX(Date key)'
    card(d,[a,z],[literal('VIEWING DATA BETWEEN ',8),label(a,9),literal(' AND ',8),label(z,9)],'left')
    card(t,['COUNTD(Actor)'],[label('COUNTD(Actor)',24,True),nl,literal('ACTORS',9)])
    e.add_set('Focus','Event')
    within=keep(e,'In region','[Focus] OR {FIXED : MAX(IF [Focus] THEN 1 ELSE 0 END)}=0')
    for n in [m,g]:
        e.add_worksheet(n)
        args=dict(label='Location',tooltip=[z]) if n==g else dict(tooltip=['Location','Details',z])
        row='Latitude (generated)'
        e.configure_layered_chart(n,columns=['Longitude (generated)'],rows=[row],filters=within if n==g else None,panes=[
            dict(mark_type='Shape',geometry='Pin',detail_extra=['Pin'],mark_sizing_off=True,selection_relaxation='disallow',
                 detail='Event',color='Period',shape='Period',shape_map=shapes,
                 mark_style={'size':'1','mark-transparency':'193'},**args)])
        e.set_computed_sort(n,'Period','MAX(Date key)')
        layers={k: k.startswith(('admin-0-','Coastline')) for k in ["9-dash-line","9-dash-line-casing","Coastline","admin-0-boundaries-bg-sub","admin-0-boundaries-dispute-sub","admin-0-boundaries-sub","admin-0-label-1st-tier","admin-0-label-2nd-tier","admin-0-label-3rd-tier","admin-0-label-4th-tier","admin-0-label-5th-tier","admin-1-boundaries-lg-parents","admin-1-boundaries-lg-parents-bg","admin-1-boundaries-md-parents","admin-1-boundaries-md-parents-bg","admin-1-boundaries-sm-parents","admin-1-boundaries-sm-parents-bg","admin-1-boundaries-supress","admin-1-boundaries-supress-bg","admin-1-label-1st-tier","admin-1-label-2nd-tier","admin-1-label-3rd-tier","admin-1-label-4th-tier","admin-1-label-5th-tier","admin-1-label-6th-tier","admin-1-label-7th-tier","admin-1-label-8th-tier","admin-1-label-9th-tier","admin1-water-lines-usa-tableau","landcover_crop","landcover_grass","landcover_scrub","landcover_wood","parks","us-admin-1-label-abbr-1st-tier","us-admin-1-label-abbr-2nd-tier","us-admin-1-label-abbr-3rd-tier"]}
        style(n,map_style=dict(map_style='light',washout=.5,layers=layers,declare_vector_style=False),
              pane_cell_style={'font-size':'8','text-align':'center'},disable_tooltip=n==g)
    e.configure_map_selection(m,tool='rectangle',lock_navigation=True)
    tip(m,[label(z,10,True),literal(' | ',10),label('Location',10,True),nl,nl,literal('NOTES    ',9,True),label('Details',9)])
    e.add_calculated_field('Last available','{EXCLUDE [Actor],[Brief],[Details],[Event] : MAX([Sequence]) }')
    e.add_calculated_field('Recent incident','MAX([Sequence])=MAX([Last available])',datatype='boolean',role='dimension',field_type='nominal')
    f=[dict(column='Recent incident',values=[True])]
    card(r,[z,'Brief'],[label(z,9,True),literal(' | ',9),label('Brief',8)],'left','top',False,f,tooltip=['Details'])
    tip(r,[label('Details',10)])
    card(p,['Actor'],[literal('● ',8),label('Actor',8)],'left','top',True,f,y=['Actor'])
    clean(e,p,label_formats=[dict(field='Actor',display='false')])
    cnt='COUNTD(Event)'
    e.add_worksheet(b)
    e.add_calculated_field('Legend','-0.058*WINDOW_MAX(COUNTD([Event]))')
    e.configure_layered_chart(b,columns=['Period'],rows=[cnt,'Legend'],panes=[
        dict(axis=cnt,mark_type='Bar',color=period,label=cnt,mark_style={'size':'1.4','mark-transparency':'193'}),
        dict(axis='Legend',mark_type='Shape',color=period,shape=period,label=period,tooltip=[cnt],mark_sizing_off=True,mark_style={'size':'0.34','mark-transparency':'193'})])
    e.configure_custom_label(b,[label(cnt,9,True)],pane_index=0)
    e.configure_custom_label(b,[dict(field=period,fontsize=8,bold=True)],pane_index=1)
    for j in [0,1]:
        tip(b,[label(cnt,11,True),literal(' events in ',10),label(period,11,True)],j)
    style(b,label_formats=[dict(field=period,display='false')],pane_datalabel_style={'text-align':'center','vertical-align':'top'},panes_style=[dict(pane_datalabel_style={'text-align':'center','vertical-align':'top'}),dict(pane_datalabel_style={'text-align':'right','vertical-align':'center','color-mode':'match'})])
    e.add_worksheet(v)
    e.configure_chart(v,'Square',size='Incidents',color='Incidents',label='Actor',label_extra=['Incidents',z])
    e.configure_custom_label(v,[dict(field='Actor',fontsize=8,bold=True),nl,dict(field='Incidents',fontsize=8,bold=True),dict(text=' EVENTS',fontsize=8),nl,dict(text='LAST ACTIVE: ',fontsize=8),dict(field=z,fontsize=8,bold=True)])
    style(v,'left','top',color_style=dict(field='Incidents',colors=['#d5d5d5','#b6c4ca','#99b5bf','#7ea6b4','#6698aa','#4f8a9f','#3b7d94','#29708a','#19647f','#0b5874','#004e6a']),pane_mark_style={'mark-transparency':'193'})
    tip(v,[label('Actor',10,True),nl,dict(sheet=dict(name=g,filter_fields=['Actor'],maxwidth=300,maxheight=300))])
    dimension(e,'Information',"'ⓘ'")
    chart(e,h,'Text',label='Information')
    e.configure_custom_label(h,[label('Information',16,True,'#03536c')])
    style(h)
    tip(h,[literal('Use the map to explore political violence in the Democratic Republic of the Congo.',10,True),nl,nl,literal('Choose a rectangle, radius or lasso. Selecting events updates the dates, latest incident and parties, yearly counts and actor distribution.'),nl,nl,literal('Hover over an actor to view locations within the selected region.')])
    def group(direction,sz,kids,sty=None):
        return dict(type='container',direction=direction,children=kids,**({'fixed_size':sz} if sz else {}),style=sty or {})
    def row(sz,*a,sty=None):return group('horizontal',sz,list(a),sty)
    def col(sz,*a,sty=None):return group('vertical',sz,list(a),sty)
    def gap(px):return dict(type='text',text=' ',font_size=1,fixed_size=px)
    def sheet(n,sz=None):return dict(type='worksheet',fit='entire',show_title=False,name=n,**({'fixed_size':sz} if sz else {}))
    def heading(s,sz,h,align='0',color='#172f41',bold=False):
        return dict(type='text',runs=[dict(text=s,font_size=sz,font_alignment=align,font_color=color,bold=bold)],fixed_size=h)
    def img(k,sz=None):
        return dict(type='bitmap',data_base64=assets[k],**({'fixed_size':sz} if sz else {}))
    line={'border-color':'#9d9d9d','border-width':'1','border-style':'solid'}
    title=row(88,gap(6),col(None,gap(4),heading('WHERE DO ACTS OF POLITICAL VIOLENCE OCCUR IN THE DRC & WHO IS INVOLVED?',15,29,'0','#142b3e',True),heading('Select points in the interactive map to filter results and view incidents within chosen area.',11,24),sheet(d)),img('acled',232),gap(46),sty=line)
    locations=col(634,gap(16),heading('LOCATIONS OF POLITICAL VIOLENCE (2015 - 2018)',13,27,'0','#142b3e',True),heading('USE MOUSE TO DRAW AREA & SELECT POINTS',8,29),sheet(m),heading('data provided by ACLED | #WorkoutWednesday Week 34 | @AnnUJackson',8,27,'0','#696969'))
    latest=col(228,sheet(t,76),gap(10),heading('MOST RECENT EVENT',10,27,'1','#363636',True),sheet(r,118),heading('MILITANTS INVOLVED',10,27,'1','#363636',True),sheet(p))
    byyear=col(None,gap(10),heading('TOTAL EVENTS',14,28,'1','#333333',True),heading('HOVER TO HIGHLIGHT YEAR ON MAP',8,22,'1','#444444'),sheet(b))
    right=col(None,gap(6),row(334,latest,gap(12),byyear),gap(13),heading('ACTORS MOST INVOLVED',13,26,'0','#142b3e',True),heading('HOVER TO VIEW DETAIL OF THEIR INVOLVEMENT IN REGION',8,30),sheet(v),gap(21))
    main=row(None,gap(13),locations,gap(34),right,gap(9),sty=line)
    allrows=row(None,gap(8),col(None,gap(8),title,gap(5),main,gap(7)),gap(8))
    assemble(e,[allrows,box('container',1147,13,39,40,direction='vertical',children=[sheet(h)]),box('container',68,173,34,34,direction='vertical',children=[img('cursor')])])
    e.add_dashboard_action(DASH,'filter',source_sheet=m,target_sheets=[t,d,r,p,b,v],fields=['Event'],event_type='on-select',caption='Explore region')
    e.add_dashboard_set_action(DASH,m,'Focus',event_type='on-select',caption='Limit tooltip to region',single_select=False,clear_option='exclude-all')
    e.add_dashboard_action(DASH,'highlight',source_sheet=b,target_sheets=[m],fields=[period],event_type='on-hover',caption='Year on map')


if __name__ == '__main__':
    build()
