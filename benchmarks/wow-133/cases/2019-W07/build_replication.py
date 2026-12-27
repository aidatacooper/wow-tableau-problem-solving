"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock,buttons = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'
TEAL = '#009999'
INK = '#253444'


def query(db, fields, tail=''):
    return db.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def packed(hp, target, fields, rows):
    extract(hp, target, [(f.split(':')[0], f.split(':')[1] if ':' in f else 's')
                         for f in fields.split('|')], rows)


def param(e, name, default, values):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=values)


def control(name, x, y, w=178):
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='compact')


def dim(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


def kept(e, test):
    dim(e, 'Visible', 'IF ' + test + ' THEN "Yes" ELSE "No" END')
    return [dict(column='Visible', values=['Yes'])]


def chart(e, name, kind, **kw):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type=kind, **kw)


def style(e, name, **kw):
    opts = dict(hide_gridlines=True, hide_col_field_labels=True, hide_row_field_labels=True,
                hide_zeroline=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **{**opts, **kw})


def hide(*fields):
    return {'per_field': [dict(field=f, scope=scope, attr='display', value='false')
                          for scope, f in fields]}


def action(e, sheet_name, field, parameter, event='on-select', aggregation='attr'):
    e.add_dashboard_action(DASH, 'parameter', source_sheet=sheet_name,
                           source_field=field, target_parameter=parameter,
                           aggregation=aggregation, event_type=event)


def heading(title, width=None, size=18):
    return text(title, 14, 10, width or W-28, 48, size, TEAL)



from math import cos, sin, tau
W, H, DASH = 800, 800, 'Valentine'
RED='#ae123a'
YEARS=dict(zip(map(str,range(2009,2020)),['#ffbeb2','#feac9d','#fc9b87','#fa8971','#f67561','#f26250','#eb4c48','#e03841','#d2283d','#c11a3b','#ae123a']))
GIFTS={'Greeting cards':'#3896c4','An evening out':'#466f9d','Jewelry':'#91b3d7','Clothing':'#9d7660','Gift card/gift certificate':'#d7b5a6','Candy':'#ed444a','Flowers':'#feb5a2'}


def model(hp,db,target):
    groups=defaultdict(dict)
    for _,year,item,value in query(db,'*'):
        groups[str(year or 'Heart')][' '.join(item.split())]=value
    rows=[]
    for year,items in groups.items():
        assert set(items)==set(GIFTS)
        for i,item in enumerate(sorted(items)):
            v=items[item]
            theta=tau*((i+1)/7+.25)
            rows.append(('Card' if year=='Heart' else 'Survey',year,item,v,cos(theta)*v,sin(theta)*v))
    packed(hp,target,'Panel|Season|Gift|Rate:n|Horizontal:n|Vertical:n',rows)


def render(e):
    import csv,base64
    entry=json.loads((ROOT/'inputs/source-lock.json').read_bytes())['extracted_data'][1]
    file=ROOT/entry['file']
    assert sha256(file.read_bytes()).hexdigest()==entry['sha256']
    buttons=[]
    with file.open(encoding='utf8',newline='') as fd:
        for row in csv.DictReader(fd):
            assert sha256(base64.b64decode(row['Content'],validate=True)).hexdigest()==row['SHA256']
            buttons.append(row['Content'])
    e.add_parameter('Type a Name',datatype='string',default_value='#WorkoutWednesday',domain_type='any')
    param(e,'Show Radar or Line','Radar',['Radar','Line'])
    for name in ['Radar','Line']:
        e.add_calculated_field('Show '+name,"[Parameters].[Show Radar or Line]='"+name+"'",datatype='boolean',role='dimension')
    dim(e,'Greeting',"IF LEN(TRIM([Parameters].[Type a Name]))=0 THEN 'TABLEAU' ELSE [Parameters].[Type a Name] END")
    dim(e,'Pronoun',"'I'")
    e.add_calculated_field('Radius Y','[Vertical]')
    e.add_calculated_field('Year position',"(INT([Season])-2009)*100")
    e.set_field_format('Rate','p0%')
    def axis(field,s,lo,hi,**attrs):
        return {'field':field,'scope':s,'attr':'space','type':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':lo,'max':hi,**attrs}
    def caption(n,field):
        chart(e,n,'Text',label=field)
        e.configure_custom_label(n,[dict(field=field,fontsize=48,bold=True,fontcolor='#333333',fontname='Tableau Medium')])
        style(e,n,hide_table_dividers=True,hide_band_color=True,hide_borders=True,hide_axes=True,disable_tooltip=True,
              pane_cell_style={'text-align':'center','vertical-align':'center'},pane_datalabel_style={'text-align':'center','vertical-align':'center','font-size':'48'})
    caption('I','Pronoun');caption('Dedication','Greeting')
    def tip(n,j=0):
        e.configure_custom_tooltip(n,[dict(text='In '),dict(field='Season',bold=True),dict(text=', '),dict(field='MIN(Rate)',bold=True),
                                        dict(text=' of people planned to spend money on '),dict(field='Gift',bold=True)],pane_index=j,show_buttons=False)
    survey=[dict(column='Panel',values=['Survey'])]
    for intro,n in [(True,'Love heart'),(False,'Radar')]:
        e.add_worksheet(n)
        x,y,y2='MIN(Horizontal)','MIN(Vertical)','MIN(Radius Y)'
        color=dict(color='Season',color_map=dict(YEARS,Heart=RED))
        e.configure_layered_chart(n,columns=[x],rows=[y,y2],hide_axes=True,
            filters=[dict(column='Panel',values=['Card'])] if intro else survey,
            panes=[dict(axis=y,mark_type='Polygon',path='Gift',tooltip=['MIN(Rate)','MIN(Year position)'],**color,
                        mark_style={'mark-transparency':'255' if intro else '52','has-stroke':'true','stroke-color':'#000000','mark-labels-show':'false'}),
                   dict(axis=y2,mark_type='Circle',detail='Gift',tooltip=['MIN(Rate)','MIN(Year position)'],**color,
                        mark_style={'mark-transparency':'180','has-stroke':'true','stroke-color':'#000000','mark-labels-show':'false','size':'0.31'})])
        if not intro:
            e.set_computed_sort(n,'Season','MIN(Year position)','DESC')
            tip(n);tip(n,1)
        ax=[axis(x,'cols',-.692,.692),axis(y,'rows',-.500,.423)] if intro else [axis(x,'cols',-.593,.494),axis(y,'rows',-.384,.403)]
        style(e,n,hide_axes=True,hide_table_dividers=True,hide_borders=True,hide_band_color=True,disable_tooltip=intro,axis_style=dict(encodings=ax))
    n='Year legend'
    chart(e,n,'Square',columns=['MIN(Year position)'],label='Season',color='Season',color_map=dict(YEARS,Heart=RED),filters=survey)
    e.configure_custom_label(n,[dict(field='Season',fontsize=9,bold=True)])
    style(e,n,hide_axes=True,disable_tooltip=True,hide_table_dividers=True,hide_borders=True,hide_band_color=True,
        axis_style={'encodings':[axis('MIN(Year position)','cols',-16,1085)]},pane_mark_style={'size':'1','mark-labels-show':'true','mark-labels-cull':'false','has-stroke':'false'},
        pane_datalabel_style={'text-align':'right','vertical-align':'center','color-mode':'match','font-size':'9'})
    n='Trend over time'
    chart(e,n,'Line',columns=['Season'],rows=['MIN(Rate)'],color='Gift',color_map=GIFTS,filters=survey)
    tip(n)
    style(e,n,hide_band_color=True,hide_table_dividers=True,hide_borders=True,header_formats=[dict(field='MIN(Rate)',attr='width',value='37')],pane_mark_style={'size':'1'},
        label_formats=[dict(field=k,attr='font-size',value='9')for k in ('Season','MIN(Rate)')],
        axis_style={'encodings':[axis('MIN(Rate)','rows',0,.616,**{'major-origin':'0','major-spacing':'0.05'})],
                    'per_field':[dict(field='MIN(Rate)',scope='rows',attr='title',value=' ')]})
    def block(x,y,w,h,label,sz=9,color='#555f6a',bold=False,align='0',italic=False):
        return zone('text',x,y,w,h,runs=[dict(text=label,font_size=sz,font_color=color,bold=bold,font_alignment=align,italic=italic)])
    def footer():
        return [block(5,763,277,33,'#WorkoutWednesday2019 Week 7',8),block(294,763,219,33,'Data | NRF.com',8,align='1'),
                block(525,763,220,33,'By: Lorna_Eden',8,align='2'),block(752,763,42,33,'WoW',9,'#ae123a',True,'1')]
    nextpage='Gift choices'
    e.add_dashboard(nextpage,W,H)
    dashboard(e,[text(' ',0,0,W,H),sheet('I',8,8,784,83),sheet('Love heart',4,91,792,545),sheet('Dedication',4,636,792,96),
        block(5,731,78,32,'Type a Name',8),zone('paramctrl',80,733,149,27,parameter='Type a Name',mode='typein',show_title=False),
        block(425,732,320,31,'Go to Actual WorkoutWednesday',9,align='2'),
        zone('navigation_button',758,735,26,26,target_dashboard=nextpage,data_base64=buttons[0],tooltip_text='Go to Actual WoW'),*footer()])
    def panel(n,x,y,w,h,radar):
        return zone('worksheet',x,y,w,h,name=n,show_title=False,fit='entire',visibility=dict(field='Show '+('Radar' if radar else 'Line'),initially_visible=radar))
    e.add_dashboard(nextpage,W,H,layout=dict(type='container',direction='floating',children=[
        text(' ',0,0,W,H),block(5,5,630,61,'♥ Valentines Day ♥',27,'#686868',True),
        block(5,59,658,36,'What gifts do people plan on spending money on?',15,'#686868',True),
        block(5,95,786,33,'NRF has surveyed consumers about how they plan to celebrate Valentine’s Day annually for over a decade.',10,italic=True),
        zone('paramctrl',669,9,122,52,parameter='Show Radar or Line',caption='Change View',mode='compact'),
        panel('Year legend',4,129,786,30,True),panel('Radar',4,159,781,571,True),
        panel('Trend over time',4,130,787,598,False),
        zone('navigation_button',16,735,26,26,target_dashboard=DASH,data_base64=buttons[1],tooltip_text='Back to Heart'),*footer()]))
    e.set_active_dashboard(DASH)

if __name__ == "__main__":
    build()
