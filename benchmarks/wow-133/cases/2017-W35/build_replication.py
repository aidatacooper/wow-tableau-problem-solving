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


W,H,DASH = 900,700,'Solar eclipse latitude'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    rows=[(k,era,dt,float(lat)) for era,dt,lat,k in sql(db,'select "BC or AC date","Calendar Date","Latitude","Eclipse type category" from @')]
    write_model(hp,target,'Type group:t|Era:t|Calendar:t|Latitude:n',rows)
    return ['All']+sorted(set(r[0] for r in rows))

def render(e,info):
    f=[]
    dimension(e,'Hemisphere',"IF [Latitude]>=0 THEN 'Northern' ELSE 'Southern' END")
    e.add_calculated_field('Period',"INT(LEFT([Calendar],2))*(IF [Era]='BC' THEN -1 ELSE 1 END)")
    dimension(e,'Period label',"STR(ABS([Period])*100)+IF [Period]<0 THEN ' BC' ELSE ' AD' END")
    dimension(e,'Range key' ,'STR([Period])')
    dimension(e,'Order key','STR([Period]+30)')
    dimension(e,'Month','MID([Calendar],6,2)')
    e.add_calculated_field('Mean latitude','[Latitude]')
    dimension(e,'Series',"[Hemisphere]+' '+[Range key]")
    e.add_calculated_field('Monthly mean',"{ FIXED [Series],[Month] : AVG([Latitude]) }")
    e.add_calculated_field('Spread','{ FIXED [Series] : MAX([Monthly mean])-MIN([Monthly mean]) }')
    e.set_field_format('Spread','n0.0')
    e.add_calculated_field('Southern limit','{ FIXED [Series] : MIN([Monthly mean]) }')
    e.add_calculated_field('Northern limit','{ FIXED [Series] : MAX([Monthly mean]) }')
    for k in ['Southern limit','Northern limit','Spread']:e.set_field_format(k,'c0.0"°";0.0"°"')
    e.set_field_format('Period','c0"00 AD";0"00 BC"')
    n='Latitude by century';e.add_worksheet(n)
    refs=['Latitude '+str(j) for j in range(5)]
    for k,val in zip(refs,[66.5,23.5,0,-23.5,-66.5]):e.add_calculated_field(k,str(val))
    colors={'Northern':'#5088FF','Southern':'#FF6000'}
    e.configure_layered_chart(n,columns=['MIN(Period)'],rows=['AVG(Latitude)','AVG(Mean latitude)'],panes=[dict(axis='AVG(Latitude)',mark_type='Line',detail='Series',size='MIN(Spread)',path='Month',color='Hemisphere',color_map=colors,tooltip=['ATTR(Period label)','MIN(Southern limit)','MIN(Northern limit)','MIN(Spread)']+['MIN('+k+')' for k in refs],mark_style={'size':'0.78'}),dict(axis='AVG(Mean latitude)',mark_type='Line',detail='Hemisphere',path='Order key',mark_style={'mark-color':'#202020','size':'0.74'})],filters=f+keep(e,'Full centuries','[Period]<=29'))
    for k,t in zip(refs,['Arctic Circle','Tropic of Cancer','Equator','Tropic of Capricorn','Antarctic Circle']):
        r=e.add_reference_line(n,axis_field='AVG(Latitude)',value_field='MIN('+k+')',formula='min',label_type='custom',label=t,tooltip=t)
        e.configure_reference_line_style(n,r.split("'")[1],{'stroke-color':'#DCDCDC','stroke-size':'1','line-pattern-only':'dotted'})
    e.configure_custom_tooltip(n,[dict(text='In '),dict(field='ATTR(Period label)',bold=True),dict(text=' in the '),dict(field='Hemisphere',bold=True),dict(text=' Hemisphere, the monthly average latitude of solar eclipses ranged '),dict(field='MIN(Spread)',bold=True),dict(text=' from '),dict(field='MIN(Southern limit)'),dict(text=' to '),dict(field='MIN(Northern limit)'),dict(text='.')],pane_index=0)
    e.set_field_format('Latitude','c0.0"°";-0.0"°";0.0"°"')
    for k in ('Southern limit','Northern limit','Latitude'):e.set_field_format(k,'*+#,##0.0"°";-#,##0.0"°"')
    style=[{'field':field,'scope':'rows','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':-90,'max':90,'major-origin':0,'major-spacing':66.5} for field in ['AVG(Latitude)','AVG(Mean latitude)']]
    style[-1].update(fold='true',synchronized='true')
    e.configure_custom_tooltip(n,[dict(field='Hemisphere',bold=True),dict(text='   Mean latitude  '),dict(field='AVG(Mean latitude)'),dict(text='°')],pane_index=1)
    style.append({'field':'MIN(Period)','scope':'cols','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':-20,'max':30})
    clean(e,n,axis_style={'encodings':style,'per_field':[dict(field='AVG(Latitude)',scope='rows',attr='title',value=' ')]},hide_gridlines=True,hide_zeroline=True,header_formats=[dict(field=v,attr='display',value='false') for v in ['AVG(Mean latitude)','MIN(Period)']])
    e.set_worksheet_rich_title(n,[dict(text='Monthly Average Latitude Range of Solar Eclipses by Century\n',fontsize=18,bold=True),dict(text='Northern ',fontsize=11,bold=True,fontcolor='#5088FF'),dict(text='vs. ',fontsize=11),dict(text='Southern ',fontsize=11,bold=True,fontcolor='#FF6000'),dict(text='Hemisphere: 1900 BC – 2999 AD',fontsize=11)])
    assemble(e,[box('worksheet',18,6,873,645,name=n,fit='entire',show_title=True),text('SOURCE: NASA',18,652,170,39,9,'#999999'),text('DESIGN BY CODEX',676,652,202,39,9,'#999999')])
if __name__ == '__main__':
    build()
