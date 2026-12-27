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


W,H,DASH=1100,800,'providers'
INPUT=0
REQUIRED_PARAMS=[]

def build():
    # No Python transformations or new database. Tableau Desktop saved the joined,
    # specialty-filtered extract from the original provider and census sources.
    _,_,path=inputs()
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        editor=TWBEditor('')
        names=dict(st='St',gndr='Gndr',pri_spec='Pri Spec',frst_nm='Frst Nm',lst_nm='Lst Nm',cty='Cty',Grd_yr='Grd yr')
        overrides={k:dict(caption=v) for k,v in names.items()}
        overrides['Grd_yr'].update(role='dimension',field_type='ordinal')
        editor.set_hyper_connection(str(path),field_overrides=overrides)
        render(editor)
        candidate=Path(tmp)/OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name,sha256(OUT.read_bytes()).hexdigest())


def render(e):
    m='Providers per Capita';t='List of Providers'
    for col in ('Pri Spec','Cty','Gndr','NPI'):e.add_shared_filter(col,all_members=True)
    e.set_field_geographic_role('st','state')
    e.set_geocoding_context(country='United States')
    e.add_calculated_field('Providers','COUNTD([NPI])',default_format='n#,##0')
    e.add_calculated_field('Providers per Capita','ROUND(COUNTD([NPI])*100000.0 / MIN([Population]),0)',default_format='n0')
    e.add_calculated_field('Known population',"IF [Population]>0 THEN 'Yes' ELSE 'No' END",datatype='string',role='dimension')
    e.set_field_format('Population','n#,##0')
    e.add_worksheet(m)
    e.configure_chart(m,mark_type='Map',geographic_field='st',color='Providers per Capita',
        tooltip=['Providers','MIN(Population)','ATTR(pri_spec)'],filters=[dict(column='Known population',values=['Yes'])])
    colors=['#f1f1f1','#d6dee6','#beccdb','#a6bbd0','#90abc5','#7c9cbb','#698db0','#577fa5','#47719a','#39648f','#2c5985']
    clean(e,m,hide_gridlines=True,hide_borders=True,map_style=dict(map_style='light',washout=100),
        color_style=dict(field='Providers per Capita',colors=colors,num_steps=5))
    e.configure_custom_tooltip(m,[dict(field='st',bold=True),dict(text=' | '),dict(field='Providers per Capita',bold=True),
        dict(text=' · '),dict(field='ATTR(pri_spec)'),dict(text=' providers per 100K population\n\n# of Providers: '),
        dict(field='Providers',bold=True),dict(text='\nPopulation: '),dict(field='MIN(Population)',bold=True)],show_buttons=False)
    e.configure_map_selection(m,tool='rectangle',show_toolbar=False,lock_navigation=True)
    e.add_worksheet(t)
    e.add_calculated_field('Padding',"''",datatype='string',role='dimension')
    cols=['NPI','frst_nm','lst_nm','gndr','Grd_yr','cty','st']
    e.configure_chart(t,mark_type='Text',rows=cols,label='Padding')
    clean(e,t,hide_row_field_labels=False,hide_table_dividers=False,hide_gridlines=True,hide_band_color=False,
          header_formats=[dict(field=k,attr='width',value=str(w)) for k,w in zip(cols,[122,148,183,79,84,205,62])]+
                         [dict(field=k,attr='color',value='#666666') for k in cols],
          cell_formats=[dict(field='st',attr='width',value='8')],disable_tooltip=True)
    def title(val,x,y,w,h,size,color='#000000',bold=False,alignment='0',italic=False):
        return box('text',x,y,w,h,runs=[dict(text=val,font_color=color,font_size=size,font_alignment=alignment,
            font_name='Tableau Bold' if bold else 'Tableau Book',bold=bold,italic=italic)])
    controls=[box('filter',935,8+52*j,155,51,field=col,worksheet=t,mode='checkdropdown',show_all=True,values='all')
              for j,col in enumerate(['Pri Spec','Cty','Gndr','NPI'])]
    assemble(e,[box('empty',0,0,W,H,style={'background-color':'#ffffff'}),
       title('Can You (Please) Performance Tune This Workbook?',11,8,914,63,22,bold=True),
       title('# Providers that Accept Medicare/Medicaid Per Capita',11,73,915,28,12,'#444444',True),
       title('Select a state to see its providers. Clearing the selection hides the list.',11,99,915,23,10,'#666666',italic=True),
       view(m,13,124,915,264),title('List of Providers',11,389,915,31,12,'#444444',True),
       view(t,13,424,915,339,fit='width'),
       title('DATA: CMS AND US CENSUS | CHALLENGE/DESIGN BY: @ITSCANDRAM',9,765,1081,29,9,'#494949',alignment='1')]+controls)
    e.add_dashboard_action(DASH,'filter',source_sheet=m,target_sheet=t,fields=['st'],event_type='on-select',
                           clear_behavior='show-none',caption='Show the practices in the selected state')


if __name__ == '__main__':
    build()
