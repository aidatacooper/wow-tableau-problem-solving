"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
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
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color,style={'background-color':GRAY})


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                settings = model(hp, db, target)
        editor = connect(target)
        render(editor, settings)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


from statistics import quantiles

W, H, DASH = 650, 650, 'NFL Quarterbacks'
STATS = {'Attempts':'Att', 'Completions':'Comp', 'Interceptions':'Int', 'Touchdowns':'TD', 'Yards':'Yds'}
METRICS = ['Lower quartile', 'Median', 'Upper quartile', 'In range']
GRAY = '#ececec'


def model(hp, db, target):
    seasons = defaultdict(list)
    for year, *values in db.execute_list_query('SELECT "Sheet", "Att", "Comp", "Int", "TD", "Yds" FROM "Extract"."Extract"'):
        seasons[year].append(values)
    records = []
    for year, rows in sorted(seasons.items()):
        record = [str(year), len(rows)]
        for sample in zip(*rows):
            low, middle, high = quantiles(sample, n=4, method='inclusive')
            record.extend([low, middle, high, sum(low <= v <= high for v in sample)])
        records.append(record)
    fields = [('Season','s'), ('Quarterbacks','i')] + [(code+' '+metric,'n') for code in STATS.values() for metric in METRICS]
    extract(hp, target, fields, records)


def render(e, settings):
    e.add_parameter('Choose a Stat', datatype='string', default_value='Touchdowns', domain_type='list', allowed_values=list(STATS))
    for metric in METRICS:
        cases = ' '.join(f'WHEN "{stat}" THEN [{code} {metric}]' for stat, code in STATS.items())
        e.add_calculated_field(metric, 'CASE [Parameters].[Choose a Stat] '+cases+' END', default_format='n#,##0.##')
    e.add_calculated_field('Spread', '[Upper quartile]-[Lower quartile]')
    e.add_calculated_field('Headline', '"The Distribution of " + [Parameters].[Choose a Stat] + " by NFL QBs"', datatype='string', role='dimension')
    e.add_worksheet('Headline')
    e.configure_chart('Headline', mark_type='Text', label='Headline')
    e.configure_worksheet_style('Headline', background_color=GRAY, disable_tooltip=True, pane_cell_style={'font-size':'13'})
    low, mid, high = 'SUM(Lower quartile)', 'SUM(Median)', 'SUM(Upper quartile)'
    tip = ['SUM(Quarterbacks)', 'SUM(In range)', high]
    name = 'Annual distribution'
    e.add_worksheet(name)
    e.configure_layered_chart(name, columns=['Season'], rows=[low,mid], panes=[
        dict(axis=low, mark_type='GanttBar', size='SUM(Spread)', tooltip=tip+[mid], mark_style={'mark-color':'#b8b6b6','size':'0.70'}),
        dict(axis=mid, mark_type='Circle', tooltip=tip+[low], mark_style={'mark-color':'#ff0000','size':'0.85','has-stroke':'true','stroke-color':'#ffffff'})])
    e.configure_worksheet_style(name, background_color=GRAY, hide_table_dividers=True, hide_col_field_labels=True,
        axis_style={'per_field':[dict(field=mid,scope='rows',attr='display',value='false'),dict(field=low,scope='rows',attr='title',value=' ')]})
    for i in range(2):
        e.configure_custom_tooltip(name, [dict(text='In '),dict(field='Season'),dict(text=' there were '),dict(field=tip[0]),
            dict(text=' QBs, '),dict(field=tip[1],bold=True),dict(text=' of whom fell between the 25th and 75th percentile.\n\nMedian    '),
            dict(field=mid,bold=True),dict(text='\n25th percentile    '),dict(field=low),dict(text='\n75th percentile    '),dict(field=high)], pane_index=i)
    e.add_worksheet('Band key')
    for field, value in [('Bottom','0'),('Center','0.5'),('Height','1')]:
        e.add_calculated_field(field, value)
    e.configure_layered_chart('Band key', rows=['MIN(Bottom)','MIN(Center)'], panes=[
        dict(axis='MIN(Bottom)', mark_type='GanttBar', size='MIN(Height)', mark_style={'mark-color':'#b8b6b6','size':'0.70'}),
        dict(axis='MIN(Center)', mark_type='Circle', mark_style={'mark-color':'#ff0000','size':'0.85'})])
    e.configure_worksheet_style('Band key', background_color=GRAY, hide_axes=True, hide_gridlines=True, disable_tooltip=True,
        axis_style={'encodings':[dict(field='MIN(Bottom)',scope='rows',min=-0.05,max=1.05,range_type='fixed',**{'class':'0'}),
                                 dict(field='MIN(Center)',scope='rows',synchronized='true',fold='true',**{'class':'0'})]})
    dashboard(e, [zone('empty',0,0,W,H,style={'background-color':GRAY}),sheet('Headline',4,3,493,58), zone('paramctrl',503,4,143,57,parameter='Choose a Stat',mode='compact'),
        sheet(name,6,64,638,480), sheet('Band key',49,560,45,73),
        *[zone('text',94,548+offset,166,28,runs=[dict(text='― '+name,font_size=10,font_alignment='0',font_color='#333333')],style={'background-color':GRAY}) for offset,name in [(0,'75th percentile'),(33,'Median'),(66,'25th percentile')]],
        text('Data from www.nfl.com  •  Inspired by FiveThirtyEight\nWorkout Wednesday  •  Original by Andy Kriebel',268,570,377,62,10)])


if __name__ == "__main__":
    build()
