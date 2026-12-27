"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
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


W,H,DASH = 800,600,'UK box office'
INPUT=0
REQUIRED_PARAMS=['Week ending']

def prepare(hp, db, target):
    # A rolling snapshot for each weekend lets the reader test film turnover.
    observations = sql(db,'''select "Date","Film",sum("Weekend Gross"),sum("Total Gross to date")
                             from @ group by 1,2 order by 1,2''')
    weeks=defaultdict(int);data=[]
    for d,film,v,g in observations:
        weeks[film]+=1
        data.append((str(d),film,weeks[film],d.to_date(),g,v))
    write_model(hp,target,'Weekend:t|Film:t|Week:i|Observation:d|Gross:i|Weekend sales:i',data)
    return sorted({r[0] for r in data},reverse=True)

def render(e,dates):
    choose(e,'Week ending',['Latest']+dates)
    dimension(e,'Latest weekend','{ FIXED : MAX([Weekend]) }')
    dimension(e,'Cutoff',"IF [Parameters].[Week ending]='Latest' THEN [Latest weekend] ELSE [Parameters].[Week ending] END")
    e.add_calculated_field('Showing',"{ FIXED [Film] : MAX(IF [Weekend]=[Cutoff] AND [Weekend sales]>0 THEN 1 ELSE 0 END) }")
    e.add_calculated_field('Takings',"IF [Showing]=1 AND [Weekend]<=[Cutoff] THEN [Weekend sales] END")
    dimension(e,'Last label',"IF [Weekend]=[Cutoff] THEN [Film] ELSE '' END")
    e.add_calculated_field('Current gross','IF [Weekend]=[Cutoff] AND [Showing]=1 THEN [Gross] END')
    # Evaluate MAX after the Film Top 10 filter. Prefix the name by the padded positive cumulative gross.
    dimension(e,'Sort title',"IF NOT ISNULL([Current gross]) THEN RIGHT('000000000000000'+STR(INT([Current gross])),15)+[Film] END")
    e.add_calculated_field('Winner',"MID(MAX([Sort title]),16)",datatype='string')
    e.add_calculated_field('Headline',"[Winner]+' is currently the highest grossing film in the UK box office'",datatype='string')
    active=keep(e,'In cinemas','[Showing]=1 AND [Weekend]<=[Cutoff]')
    e.set_field_format('Gross','c£#,##0')
    e.set_field_format('Weekend sales','c£#,##0')
    title='Box office leader'
    e.add_worksheet(title)
    e.configure_chart(title,mark_type='Text',label='AGG(Headline)',tooltip=['AGG(Winner)'],filters=active+[dict(column='Film',top=10,by='SUM(Takings)')])
    e.configure_custom_label(title,[dict(field='AGG(Headline)',fontsize=14,fontcolor='#33434C')])
    e.configure_custom_tooltip(title,[dict(text='This visualisation shows the running total gross taken in the UK box office for films currently showing in UK cinemas.\n\nWhen films stop being shown in cinemas they will drop out of the chart (no longer be visible)\n\nCurrently '),dict(field='AGG(Winner)',bold=True),dict(text=' is the highest grossing film being shown in UK cinemas.')])
    clean(e,title,background_color='#E8F4FC',hide_axes=True)
    name = 'Cumulative gross'
    e.add_worksheet(name)
    dimension(e,'Week order',"RIGHT('00' + STR([Week]), 2)")
    e.configure_layered_chart(name,columns=['MIN(Week)'],rows=['SUM(Gross)'],
        panes=[dict(axis='SUM(Gross)',mark_type='Line',color='Film',path='Week order',
                    label='ATTR(Last label)',tooltip=['SUM(Weekend sales)','SUM(Takings)'])],filters=active+[dict(column='Film',top=10,by='SUM(Takings)')])
    e.configure_custom_tooltip(name,[dict(field='Film',bold=True),dict(text='\nWas released '),dict(field='MIN(Week)'),dict(text=' weeks ago and has taken '),dict(field='SUM(Gross)',bold=True),dict(text=' so far in the UK box office')])
    clean(e,name,axis_style={'per_field':[dict(field='MIN(Week)',attr='title',scope='cols',value='Week since release'),
                      dict(field='SUM(Gross)',attr='title',scope='rows',value='Cumulative gross')]},
          pane_mark_style={'size':'1.05','mark-labels-show':'true','mark-labels-line-last':'true','mark-labels-line-first':'false'},
          pane_datalabel_style={'font-size':'9'})
    assemble(e,[view(title,15,8,769,47),view(name,10,60,780,454),
                text('Weeks since release     /     Ten current films ranked by cumulative weekend takings',16,517,577,36,10),
                text('Data from the British Film Institute',16,552,520,30,10,'#657587'),
                control('Week ending',609,528,174,65)])


if __name__ == '__main__':
    build()
