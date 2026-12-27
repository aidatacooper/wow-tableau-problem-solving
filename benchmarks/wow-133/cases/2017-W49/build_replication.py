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


W,H,DASH = 800,700,'Repeated first letters'
INPUT=0
REQUIRED_PARAMS=["Occurrence"]

def prepare(hp,db,target):
    freq=Counter();examples=[]
    for name, in sql(db,'select distinct "NAME" from @'):
        positions=[i+1 for i,ch in enumerate(name) if ch==name[0]]
        for n in (2,3,4):
            if len(positions)>=n:
                key=(str(n),name[0],str(positions[n-1]).zfill(2))
                freq[key]+=1;examples.append((*key,name,freq[key]-1))
    totals=Counter()
    for (n,ch,p),v in freq.items():totals[n,ch]+=v
    write_model(hp,target,'Nth:t|Initial:t|Position:t|Names:i|Share:n|Surname:t|Cell:t|Line:t|Slot:t',[(n,ch,p,freq[n,ch,p],freq[n,ch,p]/totals[n,ch],name,n+ch+p,str(index//8).zfill(4),str(index%8)) for n,ch,p,name,index in examples])

def render(e,info):
    choose(e,'Occurrence',['2nd','3rd','4th'])
    f=keep(e,'Show','[Nth]=LEFT([Parameters].[Occurrence],1)')
    pal=dict(zip([str(i).zfill(2) for i in range(2,14)],['#A43C1D','#C95320','#DA6524','#EC8530','#F7A94C','#F6D598','#D1E4EF','#A2C9E0','#73AACE','#4C88B5','#316894','#1F4C72']))
    e.set_field_format('Names','n#,##0')
    e.add_set('Picked','Cell',members=[])
    n='Name distribution';e.add_worksheet(n);e.set_field_format('Share','p0%')
    dimension(e,'Layer',"STR(100-INT([Position]))")
    dimension(e,'Selected occurrence','[Parameters].[Occurrence]')
    dimension(e,'Ordinal',"STR(INT([Position]))+IF INT([Position])=2 THEN 'nd' ELSEIF INT([Position])=3 THEN 'rd' ELSE 'th' END")
    e.add_calculated_field('Frequency','[Share]')
    e.set_field_format('Frequency','p0.0%')
    e.configure_chart(n,mark_type='Bar',rows=['Initial'],columns=['AVG(Share)'],size='AVG(Names)',detail='Cell',color='Layer',color_map={str(100-int(x)):y for x,y in pal.items()},tooltip=['Position','AVG(Names)','AVG(Frequency)','ATTR(Selected occurrence)','ATTR(Ordinal)'],filters=f)
    clean(e,n,axis_style={'encodings':[{'field':'AVG(Share)','scope':'cols','type':'space','attr':'space','class':'0','field-type':'quantitative','major-spacing':'0.1','major-origin':'0'}],'per_field':[dict(field='AVG(Share)',scope='cols',attr='title',value='% of Names')]},pane_mark_style={'size':'1.85'})
    e.configure_custom_tooltip(n,[dict(text='The '),dict(field='ATTR(Selected occurrence)'),dict(text=' occurrence of the letter '),dict(field='Initial',bold=True),dict(text=' appears in the '),dict(field='ATTR(Ordinal)'),dict(text=' position in '),dict(field='AVG(Names)',bold=True),dict(text=' names, which is '),dict(field='AVG(Frequency)',bold=True),dict(text=' of names starting with that letter.')])
    e.add_worksheet('Matching names');e.configure_chart('Matching names',mark_type='Text',rows=['Line'],columns=['Slot'],label='Surname',filters=keep(e,'Visible','[Picked] AND [Nth]=LEFT([Parameters].[Occurrence],1)'))
    clean(e,'Matching names',hide_axes=True,header_formats=[dict(field=k,attr=a,value=v) for k in ['Line','Slot'] for a,v in [('display','false'),('color','#FFFFFF'),('font-size','1')]],axis_style={'per_field':[dict(field=k,scope=a,attr='display',value='false') for k,a in [('Line','rows'),('Slot','cols')]]},pane_datalabel_style={'font-size':'7','mark-labels-show':'true'},pane_cell_style={'font-size':'8'})
    e.configure_custom_tooltip('Matching names',[dict(field='Surname',bold=True)])
    e.add_calculated_field('Unit','1.0')
    e.add_worksheet('Letter position')
    dimension(e,'Position number','STR(INT([Position]))')
    e.configure_chart('Letter position',mark_type='Bar',columns=['Position'],rows=['MIN(Unit)'],color='Position',color_map=pal,label='Position number',filters=f,tooltip=['COUNT(Surname)','ATTR(Selected occurrence)'])
    clean(e,'Letter position',pane_datalabel_style={'vertical-align':'middle','text-align':'center'},pane_mark_style={'mark-labels-show':'true','mark-labels-cull':'false','size':'2.1'},hide_axes=True,header_formats=[dict(field='Position',attr='color',value='#FFFFFF'),dict(field='Position',attr='font-size',value='1')],axis_style={'per_field':[dict(field='Position',scope='cols',attr='display',value='false')]})
    e.configure_custom_tooltip('Letter position',[dict(text='Position of '),dict(field='ATTR(Selected occurrence)'),dict(text=' Occurrence: '),dict(field='Position number',bold=True)])
    dimension(e,'Question text',"'Where does the '+[Parameters].[Occurrence]+' occurrence of each letter appear?'")
    e.add_worksheet('Question')
    e.configure_chart('Question',mark_type='Text',label='Question text')
    e.configure_custom_label('Question',[dict(field='Question text',fontsize=16,fontcolor='#555555')])
    clean(e,'Question',disable_tooltip=True,hide_axes=True)
    zones=[view('Question',12,4,583,46),control('Occurrence',618,3,173,57),view(n,14,133,765,394),view('Matching names',35,529,728,106,fit='width'),text('SOURCE: U.S. Census Bureau via data.world   |   #WorkoutWednesday Week 49   |   DESIGN: @VizWizBI',22,644,753,38,11)]
    dimension(e,'Legend name',"'Position of '+[Parameters].[Occurrence]+' Occurrence'")
    e.add_worksheet('Position heading')
    e.configure_chart('Position heading',mark_type='Text',label='Legend name')
    e.configure_custom_label('Position heading',[dict(field='Legend name',fontsize=10,bold=True)])
    clean(e,'Position heading',hide_axes=True,disable_tooltip=True,pane_cell_style={'text-align':'center'})
    zones.extend([view('Position heading',134,55,520,25),view('Letter position',42,79,730,53)])
    assemble(e,zones)
    e.add_dashboard_action(DASH,'highlight',source_sheet='Letter position',target_sheet=n,fields=['Position'],event_type='on-select')
    e.add_dashboard_set_action(DASH,n,'Picked',event_type='on-select',caption='List matching surnames',clear_option='exclude-all',single_select=True,selection_mode='assign')


if __name__ == '__main__':
    build()
