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
def chart(e,n,kind,x=None,y=None,**kw):
    e.add_worksheet(n)
    e.configure_chart(n,mark_type=kind,columns=x or [],rows=y or [],**kw)
    clean(e,n,hide_gridlines=True)
    return n

def state_map(e,n,color,**kw):
    e.set_field_geographic_role('State','state')
    e.set_geocoding_context(country='United States')
    return chart(e,n,'Map',geographic_field='State',color=color,**kw)

def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]

def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')


def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH = 1000,900,'Sales insights'
INPUT=0
MORE=['Annotations']
REQUIRED_PARAMS=["Year","Note 1","Tone 1","Note 2","Tone 2","Note 3","Tone 3"]

def prepare(hp,db,target):
    rows=[(str(d.year),s,c,float(v)) for d,s,c,v in sql(db,'select "Order Date","State","Product Category","Sales" from @')]
    write_model(hp,target,'Period:t|State:t|Category:t|Revenue:n',rows)
    return ['2013','2014','2015']

def render(e,info):
    choose(e,'Year',info)
    dimension(e,'Stage',"IF [Period]=[Parameters].[Year] THEN 'Current' ELSEIF INT([Period])=INT([Parameters].[Year])-1 THEN 'Previous' ELSE 'Out' END")
    f=keep(e,'Year filter',"[Stage]<>'Out'")
    e.add_calculated_field('Delta',"{ FIXED [State] : SUM(IF [Stage]='Current' THEN [Revenue] END) } / { FIXED [State] : SUM(IF [Stage]='Previous' THEN [Revenue] END) } - 1")
    e.set_field_format('Delta','p0.0%');money(e,'Revenue')
    dimension(e,'Change caption',"IF ISNULL([Delta]) THEN 'No comparison' ELSE STR(ROUND([Delta]*100,1))+'%' END")
    state_map(e,'Annual change','AVG(Delta)',filters=f,tooltip=['ATTR(Change caption)'])
    e.add_calculated_field('Sales point','[Revenue]')
    money(e,'Sales point')
    e.add_worksheet('Categories')
    e.configure_custom_tooltip('Annual change',[dict(field='State',bold=True),dict(text='  /  Sales change: '),dict(field='ATTR(Change caption)')])
    e.configure_layered_chart('Categories',axis_shelf='cols',columns=['SUM(Sales point)','SUM(Revenue)'],rows=['Category'],panes=[dict(axis='SUM(Sales point)',mark_type='Line',path='Stage',mark_style={'mark-color':'#93AAB2'}),dict(axis='SUM(Revenue)',mark_type='Circle',color='Stage',color_map={'Current':'#166A95','Previous':'#E59035'},tooltip=['SUM(Revenue)'],mark_style={'size':'1.4','mark-labels-show':'false'})],filters=f)
    clean(e,'Categories',hide_gridlines=True,header_formats=[dict(field='SUM(Revenue)',attr='display',value='false')],pane_datalabel_style={'font-size':'8'})
    def bar(t,y):
        return text(t,10,y,980,30,11,'#315579',bold=True,style={'background-color':'#D0E7F8','padding-left':'9','padding-top':'3'})
    z=[text('Sales Insights',402,3,415,44,18,bold=True),bar('Difference in Sales by State compared to the previous year',49),control('Year',827,79,159),view('Annual change',12,83,801,357),bar('Difference in Sales by Category for Current and Previous Year',445),view('Categories',17,479,963,182),bar('Insights',667)]
    edit=header('Annotations','Type a note and press Enter. Choose its tone and check the preview below before returning to Sales insights.')
    for j,t in enumerate(['Review states with increasing sales','Compare product categories','Review declining markets'],1):
        k=str(j);tone='Tone '+k;note='Note '+k
        free(e,note,t);choose(e,tone,['Positive','Neutral','Negative'],['Positive','Neutral','Negative'][j-1])
        dimension(e,'Sentence '+k,'[Parameters].['+note+']')
        dimension(e,'Status '+k,'[Parameters].['+tone+']')
        dimension(e,'Icon '+k,"CASE [Status "+k+"] WHEN 'Positive' THEN '👍' WHEN 'Negative' THEN '👎' ELSE '◆' END")
        name='Insight '+k
        chart(e,name,'Text',label='Sentence '+k,color='Status '+k,detail='Icon '+k,color_map={'Positive':'#1E70B3','Negative':'#E77722','Neutral':'#888888'})
        e.set_datasource_color_palette('Status '+k,{'Positive':'#1E70B3','Negative':'#E77722','Neutral':'#888888'})
        e.configure_custom_label(name,[dict(field='Icon '+k,fontsize=17,bold=True),dict(text='     '),dict(field='Sentence '+k,fontsize=12)])
        clean(e,name,hide_axes=True,disable_tooltip=True,pane_cell_style={'text-align':'left'})
        z.append(view(name,15,705+(j-1)*61,965,57))
        edit.extend([bar('Insight '+k,104+(j-1)*247),control(note,18,156+(j-1)*247,738,78,'typein'),control(tone,776,156+(j-1)*247,184),view(name,18,247+(j-1)*247,945,66)])
    assemble(e,z)
    e.add_dashboard('Annotations',W,H,layout=dict(type='container',direction='floating',children=edit))
    e.set_active_dashboard(DASH)


if __name__ == '__main__':
    build()
