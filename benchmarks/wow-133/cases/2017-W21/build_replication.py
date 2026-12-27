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


def sync(first, second, shelf='rows'):
    return dict(encodings=[dict(field=second, scope=shelf, synchronized='true',
                                fold='true', **{'class':'0'})],
                per_field=[dict(field=second, scope=shelf, attr='display', value='false')])


W, H, DASH = 700, 700, 'NCAA final'
POINTS = {'Made FT':1, 'Made 2pt':2, 'Made 3pt':3}
COLORS = {'Gonzaga':'#00143F','North Carolina':'#6490C6'}


def model(hp, db, target):
    from collections import Counter
    totals, counts = Counter(), Counter()
    records = []
    for event, shot, g, half, nc, scoreboard, clock in db.execute_list_query(
            f'SELECT * FROM {TABLE} ORDER BY "Half","Event ID"'):
        if shot not in POINTS:
            continue
        team = 'Gonzaga' if g else 'North Carolina'
        minute,second = map(int,clock.split(':'))
        remaining = (minute+20*(half=='1st Half'))*60+second
        pts = POINTS[shot]
        counts[team,pts] += 1
        totals[team] += pts
        records.append((team, (2400-remaining)/60, f'{remaining//60}:{second:02}',
                        totals[team], totals[team], pts, shot, g or nc, scoreboard, f'{half}-{event:03}'))
    extract(hp,target,[('Team','s'),('Minutes played','n'),('Remaining','s'),('Score','i'),
                       ('Point','i'),('Points','i'),('Shot','s'),('Play','s'),('Board','s'),('Event','s')],records)
    return totals, counts


def render(e, info):
    totals,counts = info
    name='Scoring plays'
    e.add_worksheet(name)
    e.add_calculated_field('Final score',"IF ([Team]='Gonzaga' AND [Score]="+str(totals['Gonzaga'])+") OR ([Team]='North Carolina' AND [Score]="+str(totals['North Carolina'])+") THEN [Score] END",datatype='integer')
    e.add_calculated_field('Winner label','IF NOT ISNULL([Final score]) THEN "      "+STR([Final score]) END',datatype='string',role='dimension')
    e.add_calculated_field('Time Remaining','[Minutes played]-40')
    e.set_field_format('Time Remaining','n0":00";0":00";0":00"')
    e.configure_layered_chart(name,columns=['AVG(Time Remaining)'],rows=['MAX(Score)','MAX(Point)'],
        panes=[dict(axis='MAX(Score)',mark_type='Line',color='Team',color_map=COLORS,path='Event',
                    mark_style={'size':'0.25'}),
               dict(axis='MAX(Point)',mark_type='Circle',color='Team',color_map=COLORS,size='MAX(Points)',
                    detail='Event', label='ATTR(Winner label)',mark_style={'size':'0.66','mark-labels-show':'true','mark-labels-mode':'all','mark-transparency':'255','mark-labels-cull':'false'},tooltip=['Remaining','Shot','Play','Board'])])
    e.configure_custom_tooltip(name,[dict(text='With '),dict(field='ATTR(Remaining)',bold=True),dict(text=' remaining, '),dict(field='ATTR(Play)'),dict(text=' for '),dict(field='Team',bold=True),dict(text='\nGonzaga – UNC     '),dict(field='ATTR(Board)',bold=True)],pane_index=1)
    axes=sync('MAX(Score)','MAX(Point)')
    axes['per_field'].extend([dict(field='AVG(Time Remaining)',scope='cols',attr='title',value='Time Remaining'),dict(field='MAX(Score)',scope='rows',attr='title',value='Score')])
    axes['encodings'].append(dict(field='AVG(Time Remaining)',scope='cols',range_type='fixed',min=-42,max=4,**{'class':'0'}))
    e.configure_custom_label(name,[dict(field='ATTR(Winner label)',bold=True,fontsize=13)],pane_index=1)
    unclutter(e,name,axis_style=axes,pane_datalabel_style={'text-align':'right','vertical-align':'center'})
    title=[dict(text=f"UNC ({totals['North Carolina']}) ",fontcolor=COLORS['North Carolina'],bold=True,fontsize=14,fontalignment='1'),dict(text="Bounces Back to Beat ",fontsize=14),dict(text=f"Gonzaga ({totals['Gonzaga']}) ",fontcolor=COLORS['Gonzaga'],bold=True,fontsize=14),dict(text="for NCAA Crown\n",fontsize=14),dict(text='Game Summary\n',fontsize=12,bold=True,fontalignment='1')]
    for j,label in enumerate(['FT','2pt','3pt'],1):
        title.extend([dict(text=str(counts['Gonzaga',j]),fontsize=13,bold=True,fontcolor=COLORS['Gonzaga'],fontalignment='1'),dict(text='    '+label+'    ',fontsize=10),dict(text=str(counts['North Carolina',j])+'\n',fontsize=13,bold=True,fontcolor=COLORS['North Carolina'])])
    e.set_worksheet_rich_title(name,title)
    dashboard(e,[zone('worksheet',7,4,686,649,name=name,show_title=True,fit='entire'),text('Source: NCAA                  •                  Circle size indicates free throw, two or three points',9,654,680,41,10)])
if __name__=='__main__':build()
