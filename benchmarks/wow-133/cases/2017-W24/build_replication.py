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


W,H,DASH = 1200,800,'Student survey'
INPUT=0
REQUIRED_PARAMS=["Institution","Year","Subject"]

def prepare(hp,db,target):
    with Connection(hp.endpoint,str(ROOT/json.loads((ROOT/'inputs/source-lock.json').read_bytes())['extracted_data'][1]['file'])) as other:
        words=dict(sql(other,'select * from @'))
    data=sql(db,'select "Institution",extract(year from "Year"),"Subject","Question number","Sample size","Answered 4","Answered 5" from @ where "Sample size">30 and "Answered 4"+"Answered 5" is not null')
    rows=((k,str(y),s,q,int(n),float(x),float(z),words.get(q,q).strip()) for k,y,s,q,n,x,z in data)
    info=[sorted({str(r[j]) for r in data}) for j in range(3)]
    write_model(hp,target,'School:t|Survey year:t|Field:t|Question:t|Sample:i|Four:n|Five:n|Prompt:t',rows)
    return info

def render(e,info):
    for name,vs,v in zip(REQUIRED_PARAMS,info,['The University Of York','2015','(019)  Psychology']):choose(e,name,vs,v)
    e.add_calculated_field('Agree','[Four]+[Five]')
    for name,expr in [('Mean','AVG([Agree])'),('Q1','PERCENTILE([Agree],0.25)'),('Q3','PERCENTILE([Agree],0.75)'),('Low','MIN([Agree])'),('High','MAX([Agree])')]:
        e.add_calculated_field(name,'{ FIXED [Survey year], [Field], [Question] : '+expr+' }')
    dimension(e,'Standing',"IF [Agree]>[Q3] THEN 'Above' ELSEIF [Agree]<[Q1] THEN 'Below' ELSE 'Middle' END")
    f=keep(e,'Show','[School]=[Parameters].[Institution] AND [Survey year]=[Parameters].[Year] AND [Field]=[Parameters].[Subject]')
    for field in ['Mean','Low','High','Agree']:e.set_field_format(field,'n0.0')
    dimension(e,'Question text',"[Question]+'   '+[Prompt]")
    z=[text('How does your university compare in the National Student Survey?',13,5,1175,39,18,bold=True),control('Institution',13,50,480),control('Year',511,50,170),control('Subject',704,50,480)]
    for name,field,x,w in [('Question','Question text',8,436),('Sample','MIN(Sample)',444,64),('Agree %','MIN(Agree)',508,72),('Mean %','MIN(Mean)',580,71),('Min %','MIN(Low)',651,60),('Max %','MIN(High)',711,62)]:
        sheet=name+' value'
        chart(e,sheet,'Text',[],['Question'],label=field,filters=f)
        clean(e,sheet,hide_axes=True,hide_gridlines=True,header_formats=[dict(field='Question',attr='width',value='1'),dict(field='Question',attr='font-size',value='1'),dict(field='Question',attr='color',value='#FFFFFF')],pane_cell_style={'text-align':'left' if x==8 else 'center','font-size':'8'})
        z.extend([text(name,x+3,115,w-2,29,9,bold=True),view(sheet,x,145,w,542)])
    n='Spine'
    chart(e,n,'Circle',['MIN(Agree)'],['Question'],color='Standing',color_map={'Above':'#C82522','Below':'#CB1D21','Middle':'#F88723'},tooltip=['MIN(Low)','MIN(Q1)','MIN(Mean)','MIN(Q3)','MIN(High)','ATTR(Prompt)','MIN(Sample)'],filters=f)
    e.set_datasource_color_palette('Standing',{'Above':'#C82522','Below':'#CB1D21','Middle':'#F88723'})
    e.configure_custom_tooltip(n,[dict(field='ATTR(Prompt)',bold=True),dict(text='\n'),dict(field='MIN(Agree)'),dict(text='% scored this question a 4 or 5.\nMiddle 50%: '),dict(field='MIN(Q1)'),dict(text='% – '),dict(field='MIN(Q3)'),dict(text='%\nThe average of all institutions is '),dict(field='MIN(Mean)'),dict(text='%.')])
    for lo,hi,color in [('Low','High','#EAEAEA'),('Q1','Q3','#BBBBBB')]:
        e.add_reference_band(n,axis_field='MIN(Agree)',lower_field='MIN('+lo+')',upper_field='MIN('+hi+')',lower_formula='min',upper_formula='min',scope='per-cell',fill_color=color)
    e.add_reference_line(n,axis_field='MIN(Agree)',value_field='MIN(Mean)',scope='per-cell',formula='average',label_type='none')
    clean(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,header_formats=[dict(field='Question',attr='width',value='1'),dict(field='Question',attr='font-size',value='1'),dict(field='Question',attr='color',value='#FFFFFF')],pane_mark_style={'size':'1.2'})
    z.extend([text('Percentage agreeing',881,113,300,29,10,bold=True),view(n,780,145,405,542),text('Samples over 30 only. The dot shows the selected institution. The black line shows the mean across institutions.',14,699,540,74,10)])
    for j,(label,col) in enumerate([('■  Min to max','#999999'),('■  Middle 50%','#676767'),('│  Mean','#202020'),('●  Below Q1','#CB1D21'),('●  Within','#F88723'),('●  Above Q3','#C82522')]):
        z.append(text(label,570+205*(j%3),696+32*(j//3),199,31,10,col,bold=True))
    assemble(e,z)


if __name__ == '__main__':
    build()
