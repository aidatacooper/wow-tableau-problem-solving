"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from datetime import date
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


W,H,DASH = 800,500,'Monthly births'
INPUT=0
REQUIRED_PARAMS=["County","State","Highlight year"]

def prepare(hp,db,target):
    a=sql(db,'select "County","Year","Month Code",sum("Births") from @ group by 1,2,3')
    rows=[]
    for place,y,m,total in a:
        for side in (0,1):
            rows.append((place,str(y),m,str(2*m+side).zfill(2),m+side-.5,int(total),date(2000,m,1).strftime('%B')))
    write_model(hp,target,'District:t|Vintage:t|Month number:i|Sequence:t|Step:n|Births:i|Month name:t',rows)
    return sorted({r[0] for r in rows}),sorted({r[1] for r in rows},reverse=True)

def render(e,info):
    choose(e,'State',sorted({v[-2:] for v in info[0]}),'PA')
    states=sorted({v[-2:] for v in info[0]})
    for st in states:
        choose(e,'County '+st,['All counties']+sorted({v[:-4] for v in info[0] if v.endswith(', '+st)}),'Montgomery County' if st=='PA' else 'All counties')
        e.add_calculated_field('Visible '+st,"[Parameters].[State]='"+st+"'",datatype='boolean',role='dimension')
    dimension(e,'Local county',"CASE [Parameters].[State] "+' '.join("WHEN '"+st+"' THEN [Parameters].[County "+st+"]" for st in states)+" END")
    dimension(e,'Target',"[Local county]+', '+[Parameters].[State]")
    e.add_calculated_field('Valid county',"{ FIXED : MAX(IF [District]=[Target] THEN 1 ELSE 0 END) }=1",datatype='boolean',role='dimension')

    choose(e,'Highlight year',info[1],'2015')
    dimension(e,'Emphasis',"IF [Vintage]=[Parameters].[Highlight year] THEN 'Focus' ELSE 'History' END")
    e.add_calculated_field('Width',"IF [Vintage]=[Parameters].[Highlight year] THEN 2 ELSE 0.35 END")
    f=keep(e,'Area',"RIGHT([District],2)=[Parameters].[State] AND (NOT [Valid county] OR [District]=[Target])")
    dimension(e,'State name',"CASE [Parameters].[State] WHEN 'AL' THEN 'Alabama' WHEN 'AK' THEN 'Alaska' WHEN 'AZ' THEN 'Arizona' WHEN 'AR' THEN 'Arkansas' WHEN 'CA' THEN 'California' WHEN 'CO' THEN 'Colorado' WHEN 'CT' THEN 'Connecticut' WHEN 'DE' THEN 'Delaware' WHEN 'FL' THEN 'Florida' WHEN 'GA' THEN 'Georgia' WHEN 'HI' THEN 'Hawaii' WHEN 'ID' THEN 'Idaho' WHEN 'IL' THEN 'Illinois' WHEN 'IN' THEN 'Indiana' WHEN 'IA' THEN 'Iowa' WHEN 'KS' THEN 'Kansas' WHEN 'KY' THEN 'Kentucky' WHEN 'LA' THEN 'Louisiana' WHEN 'ME' THEN 'Maine' WHEN 'MD' THEN 'Maryland' WHEN 'MA' THEN 'Massachusetts' WHEN 'MI' THEN 'Michigan' WHEN 'MN' THEN 'Minnesota' WHEN 'MS' THEN 'Mississippi' WHEN 'MO' THEN 'Missouri' WHEN 'MT' THEN 'Montana' WHEN 'NE' THEN 'Nebraska' WHEN 'NV' THEN 'Nevada' WHEN 'NH' THEN 'New Hampshire' WHEN 'NJ' THEN 'New Jersey' WHEN 'NM' THEN 'New Mexico' WHEN 'NY' THEN 'New York' WHEN 'NC' THEN 'North Carolina' WHEN 'ND' THEN 'North Dakota' WHEN 'OH' THEN 'Ohio' WHEN 'OK' THEN 'Oklahoma' WHEN 'OR' THEN 'Oregon' WHEN 'PA' THEN 'Pennsylvania' WHEN 'RI' THEN 'Rhode Island' WHEN 'SC' THEN 'South Carolina' WHEN 'SD' THEN 'South Dakota' WHEN 'TN' THEN 'Tennessee' WHEN 'TX' THEN 'Texas' WHEN 'UT' THEN 'Utah' WHEN 'VT' THEN 'Vermont' WHEN 'VA' THEN 'Virginia' WHEN 'WA' THEN 'Washington' WHEN 'WV' THEN 'West Virginia' WHEN 'WI' THEN 'Wisconsin' WHEN 'WY' THEN 'Wyoming' WHEN 'DC' THEN 'District of Columbia' ELSE [Parameters].[State] END")
    dimension(e,'Birth title',"IF NOT [Valid county] THEN 'Monthly Births in '+[State name]+' (all counties)' ELSE 'Monthly Births in '+[Local county]+', '+[State name] END")
    e.add_worksheet('Headline')
    e.configure_chart('Headline',mark_type='Text',label='Birth title')
    e.configure_custom_label('Headline',[dict(field='Birth title',bold=True,fontsize=18)])
    clean(e,'Headline',disable_tooltip=True)

    dimension(e,'End year',"IF [Emphasis]='Focus' AND [Sequence]='25' THEN [Vintage] END")
    n='Births by month';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['MIN(Step)'],rows=['SUM(Births)'],panes=[dict(axis='SUM(Births)',mark_type='Line',path='Sequence',label='ATTR(End year)',mark_style={'mark-labels-show':'true','size':'0.65','mark-labels-mode':'all','mark-labels-cull':'false'},detail='Vintage',size='MIN(Width)',color='Emphasis',color_map={'History':'#cccccc','Focus':'#000000'},tooltip=['ATTR(Month name)'])],filters=f)
    clean(e,n,hide_gridlines=True,axis_style={'per_field':[dict(field='MIN(Step)',scope='cols',attr='display',value='false'),dict(field='SUM(Births)',scope='rows',attr='title',value=' ')]})
    e.configure_custom_tooltip(n,[dict(field='ATTR(Month name)'),dict(text='  /  '),dict(field='Vintage'),dict(text='   /   '),dict(field='SUM(Births)',bold=True),dict(text=' births')])
    def tile(name,sz):return dict(type='worksheet',name=name,show_title=False,fit='entire',fixed_size=sz)
    ctrls=[dict(type='paramctrl',parameter=p,mode='compact',fixed_size=w) for p,w in [('State',165),('County',419),('Highlight year',216)]]
    ctrls[1:2]=[dict(type='paramctrl',parameter='County '+st,mode='compact',visibility=dict(field='Visible '+st,initially_visible=st=='PA')) for st in states]
    months=[dict(type='empty',fixed_size=68)]+[dict(type='text',text=m,font_size=9,fixed_size=59) for m in 'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split()]
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',children=[tile('Headline',45),dict(type='container',direction='horizontal',fixed_size=61,children=ctrls),tile(n,354),dict(type='container',direction='horizontal',children=months)]))
    e.set_active_dashboard(DASH)
if __name__=='__main__':build()
