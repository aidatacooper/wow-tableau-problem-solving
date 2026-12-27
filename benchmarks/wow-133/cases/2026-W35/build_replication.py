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


W,H,DASH=1000,800,'cyclones'
INPUT=0
REQUIRED_PARAMS=["Date convention"]

def build():
    raw, data = inputs()
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        editor = TWBEditor('')
        editor.set_hyper_connection(str(raw), **globals().get('CONNECTION',{}))
        render(editor)
        book=Path(tmp)/OUT.name
        editor.save(book)
        book.replace(OUT)
    print(OUT.name,sha256(OUT.read_bytes()).hexdigest())

def boxtext(value,x,y,w,h,size=11,color='#333333',**opts):
    return box('text',x,y,w,h,runs=[dict(text=value,font_size=size,font_color=color,**opts)])

CONNECTION=dict(field_overrides={'Season':{'role':'dimension','field_type':'ordinal'},
                                 'USA SSHS':{'role':'dimension','field_type':'ordinal'}})

def render(e):
    m='Historical Cyclone Maps';legend='Legend';system='Tropical Storm System'
    e.add_parameter('Date convention',datatype='string',domain_type='list',allowed_values=['Source dates','Published chart'],default_value='Source dates')
    calc=e.add_calculated_field
    calc(system,"CASE [USA SSHS] WHEN -5 THEN 'Unknown' WHEN -4 THEN 'Post-tropical' WHEN -3 THEN 'Miscellaneous disturbances' WHEN -2 THEN 'Subtropical' WHEN -1 THEN 'Tropical depression' WHEN 0 THEN 'Tropical storm' WHEN 1 THEN 'Category 1' WHEN 2 THEN 'Category 2' WHEN 3 THEN 'Category 3' WHEN 4 THEN 'Category 4' WHEN 5 THEN 'Category 5' END",datatype='string',role='dimension')
    calc('ISO DateTime',"IF [Parameters].[Date convention]='Source dates' OR YEAR([Recorded at]) < 1900 THEN [Recorded at] ELSEIF DAY([Recorded at])<=12 THEN DATEADD('minute', DATEPART('hour',[Recorded at])*60+DATEPART('minute',[Recorded at]),DATETIME(MAKEDATE(YEAR([Recorded at]),DAY([Recorded at]),MONTH([Recorded at])))) END",datatype='datetime',role='dimension',field_type='ordinal')
    calc('Start date',"{ FIXED [Name], [Season] : MIN(DATE([ISO DateTime])) }",datatype='date',role='dimension',field_type='ordinal')
    calc('Track time',"STR([ISO DateTime])",datatype='string',role='dimension')
    calc('Position time',"STR([Recorded at])",datatype='string',role='dimension')
    calc('Valid time',"IF NOT ISNULL([ISO DateTime]) THEN 'Yes' END",datatype='string',role='dimension')
    e.add_shared_filter('Season',values=['2026'])
    e.add_shared_filter('MY(Start date)',values=['202606'])
    e.set_field_geographic_role('LAT','latitude')
    e.set_field_geographic_role('LON','longitude')
    palette=dict(zip(["Unknown","Post-tropical","Miscellaneous disturbances","Subtropical","Tropical depression","Tropical storm","Category 1","Category 2","Category 3","Category 4","Category 5"],["#64727d","#bce4d8","#89c8cc","#59acbe","#358ead","#316f96","#ffc685","#f5a645","#f49234","#e96b20","#9e3d22"]))
    e.set_field_format('LAT','n0.0###')
    e.set_field_format('LON','n0.0###')
    e.set_field_format('USA Wind','n0')
    x='AVG(LON)';y='AVG(LAT)';wind='SUM(USA Wind)';tm='Track time'
    filters=[dict(column='Valid time',values=['Yes'])]
    e.add_worksheet(m)
    e.configure_layered_chart(m,columns=[x],rows=[y,y],filters=filters,
        panes=[dict(axis=y,mark_type='Line',detail='SID',detail_extra=['Name'],path=tm,
              tooltip=[wind,'ATTR(Tropical Storm System)','ATTR(Position time)'],
              mark_style={'size':'0.47','mark-color':'#f6f5f0','mark-labels-show':'false'}),
            dict(axis=y,mark_type='Circle',detail='SID',detail_extra=['Name',tm],color=system,color_map=palette,
              size=wind,tooltip=['ATTR(Position time)'],mark_style={'size':'0.70','has-stroke':'false','mark-labels-show':'false'})])
    bg='#232e37'
    clean(e,m,hide_gridlines=True,hide_borders=True,map_style={'map_style':'dark','washout':.18},
        background_color='#16222b',size_style=dict(field=wind,type='rangesize',min_size=.163,max_size=.68))
    e.configure_map_selection(m,tool='rectangle',show_toolbar=True,lock_navigation=False)
    for j in (0,1):
        e.configure_custom_tooltip(m,[dict(field='Name',bold=True),dict(text='   ·   '),dict(field=system if j else 'ATTR(Tropical Storm System)'),
          dict(text='\nUSA wind   '),dict(field=wind,bold=True),dict(text=' kt\nObservation   '),dict(field='ATTR(Position time)'),
          dict(text='\nStorm ID   '),dict(field='SID')],show_buttons=False,pane_index=j)
    e.add_worksheet(legend)
    calc('Distinct times','COUNTD([ISO DateTime])',datatype='integer',default_format='n#,##0')
    e.configure_chart(legend,mark_type='Bar',columns=['Distinct times'],rows=['USA SSHS'],color=system,color_map=palette,
        label=system,filters=filters)
    clean(e,legend,hide_gridlines=True,hide_axes=True,hide_zeroline=True,hide_borders=True,hide_band_color=True,
        label_formats=[dict(field='USA SSHS',attr='display',value='false')],background_color=bg,
        pane_mark_style={'mark-labels-show':'true','mark-labels-cull':'false','size':'0.63'},
        pane_datalabel_style={'color':'#ffffff','font-size':'9','font-weight':'bold','color-mode':'user','text-align':'right'})
    e.configure_custom_tooltip(legend,[dict(field=system,bold=True),dict(text='\nUSA SSHS   '),dict(field='USA SSHS'),dict(text='\nDistinct observation times   '),dict(field='Distinct times')],show_buttons=False)
    def label(v,x1,y1,w,h,sz=10,color='#f8fafc',bold=False):
        return boxtext(v,x1,y1,w,h,sz,color,bold=bold,font_alignment='0')
    children=[box('empty',0,0,W,H,style={'background-color':bg}),
        label('Tropical cyclone tracks',19,11,786,47,22,bold=True),
        label('Size shows USA wind speed in knots. Select a storm category to highlight its track points.',20,61,946,30,11,'#c6dae7'),
        view(m,12,103,750,646),view(legend,778,305,209,432),
        label('OBSERVATION TIMES',782,268,205,30,10,'#c6dae7',True),
        box('filter',780,105,202,49,field='Season',worksheet=m,mode='checkdropdown',show_all=True,values='database'),
        box('filter',780,156,202,49,field='MY(Start date)',worksheet=m,mode='checkdropdown',show_all=True,values='relevant'),
        control('Date convention',780,207,202,49),
        label('Start month uses the first recorded time for each season and storm name.',17,755,640,34,9,'#c6dae7'),
        label('#WOW2026 W35     /     IBTrACS   ·   Makeover Monday',678,755,318,34,9,'#c6dae7')]
    assemble(e,children)
    e.add_dashboard_action(DASH,action_type='highlight',source_sheets=[legend,m],target_sheets=[m,legend],fields=[system],caption='Highlight storm category',event_type='on-select')

if __name__ == '__main__':
    build()
