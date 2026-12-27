"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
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
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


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
                info = model(hp, db, target)
        editor = connect(target)
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


W, H, DASH = 800, 1000, 'Blind tasting'
PALETTES = {'Red': {'Correct':'#b50e36','Partial':'#fda28d','Wrong':'#d7d7d7'},
            'White': {'Correct':'#91ae00','Partial':'#f8c47c','Wrong':'#d7d7d7'}}


def model(hp, db, target):
    samples = db.execute_list_query(f'''SELECT *, SUM("Score") OVER (PARTITION BY "Taster","Wine Type")
                                        FROM {TABLE}''')
    records = []
    for category,score,taster,kind,wine,total in samples:
        status = {1:'Correct',0.5:'Partial',0:'Wrong'}[score]
        records.append((kind,wine,category,f'Taster {taster}',score,status,total,f'{total:g}'))
    extract(hp,target,[('Type','s'),('Wine','s'),('Question','s'),('Taster','s'),('Points','n'),
                       ('Outcome','s'),('Total','n'),('Score text','s')],records)


def render(e, _):
    zones = [text('Blind leading the blind',10,1,769,32,17),
             text('Results of the Oxford-Cambridge Varsity blind-tasting match, February 15th 2017',12,33,775,28,10)]
    names = []
    e.add_calculated_field('Test', "IF [Question]='Grape' THEN ' Grape' ELSE 'Country' END",datatype='string',role='dimension')
    e.add_calculated_field('Ranking', "[Total]*100+INT(REPLACE([Taster],'Taster ',''))")
    e.add_calculated_field('Judgement','[Type] + " " + [Outcome]',datatype='string',role='dimension')
    swatches = {kind+' '+key:color for kind,palette in PALETTES.items() for key,color in palette.items()}
    for n,(kind, colors) in enumerate(PALETTES.items()):
        y = 63+n*503
        heat, scores = kind+' wines', kind+' scores'
        selectors = [dict(column='Type',values=[kind])]
        names.extend([heat,scores])
        for name in [heat,scores]:
            e.add_worksheet(name)
        e.configure_chart(heat, mark_type='Square', rows=['Taster'], columns=['Wine','Test'],
                          color='Judgement', color_map=swatches, filters=selectors,
                          sort_descending='AVG(Ranking)',sort_field='Taster',tooltip=['SUM(Points)','AVG(Total)'])
        unclutter(e,heat,pane_mark_style={'has-stroke':'true','stroke-color':'#bbbbbb','size':'1.72' if n==0 else '1.46'})
        e.configure_chart(scores, mark_type='Text', rows=['Taster'], label='Score text',
                          sort_descending='AVG(Ranking)', sort_field='Taster',filters=selectors,tooltip=['AVG(Total)'])
        unclutter(e, scores, hide_axes=True,header_formats=[dict(field='Taster',attr='width',value='65')],axis_style=dict(per_field=[dict(field='Taster',scope='rows',attr='display',value='false')]))
        zones.extend([text(kind+' wine (click Taster to highlight)',8,y,340,34,11),
            text('Correct   1',352,y,117,34,10,colors['Correct']),
            text('Partial   0.5',470,y,117,34,10,'#ad6033'),text('Incorrect   0',588,y,135,34,10,'#707070'),
            text('Score',731,y+39,67,36,10),
            sheet(heat,7,y+38,659,438-67*n),sheet(scores,669,y+79,128,397-67*n)])
    dashboard(e,zones)
    e.add_dashboard_action(DASH, action_type='highlight',source_sheets=names,target_sheets=names,
                           fields=['Taster'],caption='Compare taster across wines')


if __name__ == "__main__":
    build()
