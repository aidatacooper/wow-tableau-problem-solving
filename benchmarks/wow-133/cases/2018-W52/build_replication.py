"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
from math import ceil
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


W,H,DASH = 1000,1200,'Nobel timelines'
INPUT=0

REQUIRED_PARAMS=["SORT BY"]

def make_cap():
    """Small opaque end cap on a transparent marker canvas."""
    import zlib,struct
    def chunk(tag,buf):
        return struct.pack('>I',len(buf))+tag+buf+struct.pack('>I',zlib.crc32(tag+buf))
    width=64
    row=b'\0'+b''.join(bytes([0,0,0,255 if 24<=i<40 else 0]) for i in range(width))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',64,64,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(row*width))+chunk(b'IEND',b'')

def build():
    path,=inputs()
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        e=TWBEditor('')
        e.set_hyper_connection(str(path))
        cap=Path(tmp)/'Endpoint.png';cap.write_bytes(make_cap())
        render(e,str(cap))
        target=Path(tmp)/OUT.name
        e.save(target)
        target.replace(OUT)
    print(OUT.name,sha256(OUT.read_bytes()).hexdigest())

def render(e,cap):
    opt=['ALPHABETICAL']+[f'{p} DATE ({q})' for p in ('BIRTH','PRIZE','DEATH') for q in ('OLDEST','NEWEST')]
    choose(e,'SORT BY',opt)
    cats=dict(CHEMISTRY='#6388b4',ECONOMICS='#ffae34',LITERATURE='#ef6f6a',MEDICINE='#bb7693',PEACE='#55ad89',PHYSICS='#c3bc3f')
    f=[dict(column='Laureate Type',values=['Individual'])]
    dimension(e,'Person','UPPER([Full Name])')
    dimension(e,'Field','UPPER([Category])')
    e.add_calculated_field('Award','MAKEDATE(INT([Year]),12,10)',datatype='date',role='dimension')
    def dates(field):
        return f"STR(MONTH([{field}]))+'/'+STR(DAY([{field}]))+'/'+STR(YEAR([{field}]))"
    dimension(e,'Prize day',dates('Award'))
    dimension(e,'Dates',dates('Birth Date')+"+' - '+IF ISNULL([Death Date]) THEN 'TODAY' ELSE "+dates('Death Date')+" END")
    for field in ['Field','Prize day']:
        lo='{EXCLUDE [Field],[Prize day] : MIN(['+field+'])}'
        hi='{EXCLUDE [Field],[Prize day] : MAX(['+field+'])}'
        dimension(e,field+' list',lo+"+IF "+lo+"="+hi+" THEN '' ELSE ' / '+"+hi+' END')
    for name,field in [('Birth','[Birth Date]'),('Death','[Death Date]'),('Prize','[Award]'),('Current','TODAY()'),('First award','#1901-12-10#')]:
        e.add_calculated_field(name+' position',"DATEDIFF('day',#1899-12-30#,"+field+")")
    e.add_calculated_field('Open end','IF ISNULL([Death Date]) THEN [Current position] END')
    e.add_calculated_field('End date value','IFNULL([Death position],[Current position])')
    e.add_calculated_field('Lifespan','[End date value]-[Birth position]')
    choices=['0','[Birth position]','-[Birth position]','[Prize position]','-[Prize position]','[End date value]','-[End date value]']
    e.add_calculated_field('Order value',"CASE [Parameters].[SORT BY] "+' '.join("WHEN '"+s+"' THEN "+v for s,v in zip(opt,choices))+' END')
    measures=['MIN(Birth position)','MIN(Death position)','MIN(Prize position)','MIN(Open end)']
    e.set_shape_palette('Measure Names',{key:cap if i==3 else ':filled/circle' for i,key in enumerate(measures)},palette='Life')
    e.set_datasource_color_palette('Field',cats)
    e.set_compound_color_palette(['Measure Names','Field'],[dict(values=[expr,cat],color=['#aab6b0','#767676',color,'#767676'][i])for cat,color in cats.items() for i,expr in enumerate(measures)])
    n='Timeline';e.add_worksheet(n)
    x,y='MIN(Birth position)','Multiple Values'
    e.configure_layered_chart(n,axis_shelf='cols',columns=[x,y],rows=['Person'],filters=f,
        panes=[dict(axis=x,mark_type='GanttBar',label='Person',labels=['Dates'],size='MIN(Lifespan)',
            tooltip=['MIN(Order value)','MIN(First award position)','MIN(Current position)','ATTR(Prize day list)','ATTR(Field list)'],
            mark_style={'size':'0.34','mark-color':'#a9b5ae','has-stroke':'false','mark-labels-show':'true','mark-labels-cull':'false','has-halo':'false'}),
            dict(axis=y,mark_type='Shape',color='Measure Names',color_extra=['Field'],shape='Measure Names',measure_values=measures,
                 detail='Prize day',tooltip=['Dates','MIN(Current position)','MIN(First award position)'],mark_style={'size':'1','mark-labels-show':'false'})])
    e.set_computed_sort(n,'Person','MIN(Order value)','ASC')
    e.configure_custom_label(n,[dict(text='\n'),dict(text='\n'),dict(field='Person',fontsize=8,bold=True,fontcolor='#333333'),dict(text='\n'),dict(field='Dates',fontsize=7,bold=True,fontcolor='#383838')],pane_index=0)
    for j in (0,1):
        e.configure_custom_tooltip(n,[dict(field='Person',bold=True,fontsize=10),dict(text=' | '),dict(field='ATTR(Field list)' if j==0 else 'Field',bold=True,fontsize=10),*([dict(text='\n'),dict(field='Dates')] if j==0 else []),dict(text='\n\nAWARDED PRIZE ON  '),dict(field='ATTR(Prize day list)' if j==0 else 'Prize day',bold=True)],pane_index=j,show_buttons=False)
    for a,field in [('DECEMBER 1901','First award position'),('TODAY','Current position')]:
        e.add_reference_line(n,axis_field=x,value_field='MIN('+field+')',scope='per-pane',formula='min',label_type='custom',label=a,tooltip=a,pane_index=0)
    clean(e,n,hide_gridlines=True,hide_zeroline=True,hide_borders=True,hide_axes=True,
        axis_style={'encodings':[{'field':x,'scope':'cols','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':-35200,'max':53980}]},
        label_formats=[dict(field='Person',display='false')],cell_formats=[dict(field='Person',height='56')],pane_formats=[dict(scope='rows',attr='band-color',value='#f5f5f5')],table_formats=[dict(scope='rows',attr='band-size',value='1')],
        pane_datalabel_style={'color-mode':'auto','font-size':'8'},pane_cell_style={'text-align':'center','vertical-align':'bottom'})
    for j,side in enumerate(('left','right')):
        e.configure_reference_line_style(n,'refline'+str(j),{'fill-above':'#00000000','fill-below':'#00000000','line-visibility':'on','line-pattern-only':'dotted','text-align':side,'vertical-align':'top'})
    k='Legend';e.add_worksheet(k)
    e.configure_chart(k,'Text',columns=['Field'],color='Field',label='Field',color_map=cats,filters=f)
    e.configure_custom_label(k,[dict(field='Field',bold=True,fontsize=11)])
    clean(e,k,hide_axes=True,hide_borders=True,hide_gridlines=True,hide_band_color=True,label_formats=[dict(field='Field',display='false')],
        pane_cell_style={'text-align':'center','vertical-align':'center'},pane_datalabel_style={'color-mode':'match','text-align':'center','vertical-align':'center'})
    e.configure_custom_tooltip(k,[dict(text='CLICK TO FILTER',bold=True)],show_buttons=False)
    z=[text(' ',0,0,W,H,1),text('NOBEL LAUREATES, 1901 TO PRESENT',49,7,725,66,20,'#182333',bold=True),control('SORT BY',818,13,169,53),
        view(k,12,74,976,48),view(n,12,127,973,1035,'width'),
        box('text',12,1163,972,35,runs=[dict(text=' #WORKOUTWEDNESDAY2018 WEEK 52 | DATA: KAGGLE | WORKOUT BY: ',font_size=9,font_alignment='1',font_color='#203644'),dict(text='@ANNJACKSON',font_size=9,font_color='#b8ac30',font_alignment='1')])]
    assemble(e,z)
    e.add_dashboard_action(DASH,'filter',source_sheet=k,target_sheet=n,fields=['Field'],event_type='on-select',caption='Filter by prize')


if __name__ == '__main__':
    build()
