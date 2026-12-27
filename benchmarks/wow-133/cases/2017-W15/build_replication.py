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


W, H, DASH = 800, 600, 'League leaders'
COLORS = {'Leicester City':'#0053a0','Manchester City':'#98c5e9','Arsenal':'#ef0107',
          'Manchester United':'#da020e','Liverpool':'#d00027','Aston Villa':'#8ccce5',
          'Crystal Palace':'#1b458f','West Ham United':'#60223b'}


def model(hp, db, target):
    rows=db.execute_list_query(f'SELECT "Team Name","Match Day","Points Total" FROM {TABLE}')
    days=sorted(set(int(d) for _,d,_ in rows))
    extract(hp,target,[('Team','s'),('Round','i'),('Points','i')],rows)
    return days

def render(e, days):
    e.add_calculated_field('Level of Detail','IF [Points]={ FIXED [Round] : MAX([Points]) } THEN 1 ELSE 0 END')
    tie='CASE [Team] '+' '.join("WHEN '"+team+"' THEN "+str(num) for num,team in enumerate(sorted(COLORS,reverse=True)))+' ELSE 0 END'
    e.add_calculated_field('Team order','100*[Level of Detail]+('+tie+')/100.0')
    e.add_calculated_field('Match Day','[Round]',datatype='integer',role='dimension',field_type='ordinal')
    e.add_calculated_field('Table Calculation','IIF(WINDOW_MAX(SUM([Points]))=SUM([Points]),1,0)',table_calc='Table')
    e.add_calculated_field('Last time','{ FIXED [Team] : MIN(IF [Level of Detail]=1 THEN [Round] END) }')
    e.add_calculated_field('Count total','IF [Match Day]=[Last time] THEN { FIXED [Team] : SUM([Level of Detail]) } END')
    left,right='SUM(Level of Detail)','Table Calculation'
    name = 'Days at the top'
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Bar', rows=['Team'], columns=[left,right], color='Team',
                      color_map=COLORS, sort_descending='SUM(Team order)', label='MIN(Count total)',detail='Match Day',tooltip=[right,left],table_calc_overrides={right:[dict(ordering_type='Field',ordering_field='Team')]},sort_field='Team',filters=[dict(column='Team',values=list(COLORS))])
    unclutter(e, name, hide_gridlines=True,hide_axes=True, pane_mark_style={'mark-labels-show':'true','size':'1.48','has-stroke':'false'})
    e.configure_custom_tooltip(name,[dict(text='Team Name:\t'),dict(field='Team',bold=True),dict(text='\nTimes First LOD:\t'),dict(field=left,bold=True),dict(text='\nMatch Day:\t'),dict(field='Match Day'),dict(text='\nTime First TC along Team Name:\t'),dict(field=right,bold=True)])
    dashboard(e,[text('How many times has a team been top of the Premier League?',26,9,760,49,16),
                 text('Level of Detail',176,46,296,26,10),text('Table Calculation',482,46,296,26,10),sheet(name,12,75,776,511)])


if __name__ == "__main__":
    build()
