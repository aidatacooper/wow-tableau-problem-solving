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


W,H,DASH=800,700,'london'
INPUT=0
REQUIRED_PARAMS=["Location","Miles"]

def prepare(hp,db,target):
    rows=sql(db,'''SELECT "Latitude","Longitude","Month","LSOA name",'ID'||CAST(DENSE_RANK() OVER(ORDER BY "Crime ID") AS TEXT),1
        FROM @ WHERE "Latitude" IS NOT NULL AND "Longitude" IS NOT NULL AND "Crime ID" IS NOT NULL''')
    write_model(hp,target,'Y:n|X:n|Month:t|Area:t|Incident:t|Reports:i',rows)


def render(e,info):
    choose(e,'Location',['Buckingham Palace','St Pauls Cathedral'],'St Pauls Cathedral')
    e.add_parameter('Miles',datatype='integer',domain_type='range',min_value='1',max_value='10',granularity='1',default_value='5')
    calc=e.add_calculated_field
    calc('Origin',"IF [Parameters].[Location]='Buckingham Palace' THEN MAKEPOINT(51.501364,-0.1440787) ELSE MAKEPOINT(51.5138453,-0.0983506) END",'spatial','measure','nominal')
    calc('Spot','MAKEPOINT([Y],[X])','spatial','measure','nominal')
    calc('Metres',"DISTANCE([Origin],[Spot],'m')")
    dimension(e,'Ring','STR(INT(FLOOR([Metres]/10)))')
    dimension(e,'Focus',"'Number of Crimes within '+STR([Parameters].[Miles])+' miles of '+[Parameters].[Location]")
    filters=keep(e,'Radius','[Metres]<=[Parameters].[Miles]*1609.344')
    calc('Crimes','COUNTD([Incident])',datatype='integer')
    e.set_field_format('Crimes','n#,##0')
    e.set_field_format('Reports','n#,##0')
    def palette():
        # Interpolate the colour wheel around the first five miles and extend the red to indigo section outside.
        stops=[(0,'1ba4c6'),(90,'1ba4c6'),(145,'34bebe'),(203,'24b392'),(250,'34a65c'),(304,'70a831'),
               (350,'c8bc22'),(390,'ffc51b'),(450,'f88614'),(500,'e44325'),(535,'ea3540'),
               (600,'f85c85'),(633,'ff7bab'),(700,'c86ac0'),(751,'896fc3'),(805,'507cba')]
        def rgb(v):return bytes.fromhex(v)
        def color(k):
            j=k if k<=805 else 428+377*(k-805)/804
            for (a,x),(b,y) in zip(stops,stops[1:]):
                if j<=b:
                    return '#'+''.join('%02x'%round(v+(w-v)*(j-a)/(b-a)) for v,w in zip(rgb(x),rgb(y)))
        return {str(i):color(i) for i in range(1610)}
    for n in ('By area','By month'):
        chart(e,n,'Line',['Month'],['Crimes'],filters=filters,label='Crimes')
        clean(e,n,hide_borders=True,hide_gridlines=True,hide_band_color=True,hide_zeroline=True,
            axis_style={'per_field':[dict(field='Crimes',scope='rows',attr='display',value='false')]},
            pane_mark_style={'mark-color':'#000000','size':'0.34' if n=='By area' else '1.0','mark-labels-show':'true',
                'mark-labels-mode':'range','mark-labels-cull':'false'},
            pane_datalabel_style={'font-size':'9','color':'#222222','color-mode':'user'})
    n='London';e.add_worksheet(n);y='Latitude (generated)';x='Longitude (generated)'
    e.configure_layered_chart(n,columns=[x],rows=[y,y],filters=filters,panes=[
        dict(axis=y,mark_type='Circle',geometry='Spot',detail='Incident',detail_extra=['Spot','Area'],size='SUM(Reports)',
            color='Ring',color_map=palette(),selection_relaxation='disallow',
            mark_style={'size':'0.466'}),
        dict(axis=y,mark_type='Circle',geometry='Origin',detail='Focus',detail_extra=['Origin'],tooltip=['Crimes'],
            selection_relaxation='disallow',mark_style={'size':'1.46','mark-color':'#ffffff','has-stroke':'false','has-halo':'false'})])
    clean(e,n,hide_gridlines=True,hide_borders=True,map_style={'map_style':'dark','washout':.20},
        background_color='#000000',size_style=dict(field='SUM(Reports)',type='rangesize',min_size=.02147,max_size=1))
    for ix,field,amount,sub in [(0,'Area','SUM(Reports)','By area'),(1,'Focus','Crimes','By month')]:
        nl=dict(text='\n')
        e.configure_custom_tooltip(n,[dict(field=field,bold=bool(ix),fontcolor='#111e29' if ix else '#787878'),nl,
                dict(text='Number of Crimes: ',fontcolor='#787878'),dict(field=amount,bold=True,fontcolor='#111e29'),
                nl,nl,dict(sheet=dict(name=sub,filter_fields=[field],maxwidth=300,maxheight=300))],pane_index=ix,show_buttons=False)
    def txt(val,sz=9,par=False,b=False):
        return dict(font_name='Tableau Book',font_alignment='0',font_color='#ffffff',font_size=sz,bold=b,
                    **({'parameter':val} if par else {'text':val}))
    black=dict(background_color='#000000')
    zones=[box('empty',0,0,W,H,style=black),
        box('text',12,10,772,35,runs=[txt('#WOW2020 Week 34:',18)]),
        box('text',12,46,783,35,runs=[txt('Can you show all the crimes within ',18),txt('Miles',18,True),txt(' miles of ',18),txt('Location',18,True),txt('?',18)]),
        view(n,12,91,776,565),
        box('empty',627,89,170,148,style=black),
        box('text',632,91,152,20,runs=[txt('Location',9,b=True)]),
        box('paramctrl',632,111,157,44,parameter='Location',mode='list',show_title=False,style=black),
        box('text',632,163,155,23,runs=[txt('Within X Miles',9,b=True)]),
        box('paramctrl',632,186,157,49,parameter='Miles',mode='slider',show_title=False,style=black),
        box('text',12,664,220,24,runs=[txt('#WOW2020 Week 34',9,b=True)]),
        box('text',330,664,237,24,runs=[txt('Data: data.police.uk',9,b=True)]),
        box('text',614,664,184,24,runs=[txt('Designed by: @_Lorna_Brown',9,b=True)])]
    assemble(e,zones)
    for obj in ['By area','By month',DASH]:e.set_window_state(obj,zoom_entire_view=True)
    e.configure_map_selection('London',tool='rectangle',lock_navigation=True)


if __name__ == '__main__':
    build()
